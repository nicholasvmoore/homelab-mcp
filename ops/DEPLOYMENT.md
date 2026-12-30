# Deploying homelab-mcp

This guide installs the single `homelab-mcp` binary behind Caddy and systemd on a Linux host. All addresses and domains below use RFC 5737 test ranges and `example.internal`.

## Build the single binary

Install Blood 0.0.24, Clang 16 or newer, OpenSSL, and curl on the build host. Compile the release binary:

```sh
blood pkg fetch
blood check
blood test
blood build homelab_obs_mcp.main --release --opt 2 -o homelab-mcp
sudo install -m 0755 homelab-mcp /usr/local/bin/homelab-mcp
```

Verify the installed binary:

```sh
homelab-mcp version --json
```

## Prepare the host account and directories

Create a dedicated system user with no interactive login shell and private state directories:

```sh
sudo useradd --system --home-dir /var/lib/homelab-mcp --shell /usr/sbin/nologin homelab-mcp
sudo install -d -o homelab-mcp -g homelab-mcp -m 0700 /var/lib/homelab-mcp /var/lib/homelab-mcp/pki
sudo install -d -o root -g homelab-mcp -m 0750 /etc/homelab-mcp
```

All commands below pass `--db /var/lib/homelab-mcp/gateway.db`. You can export `HOMELAB_MCP_DB=/var/lib/homelab-mcp/gateway.db` instead of repeating `--db`.

## Import an existing CA or create a local CA

If your homelab already runs an internal CA such as Caddy's internal PKI, import its CA certificate into SQLite as a trusted/external CA (imported CAs cannot sign client certificates):

```sh
sudo -u homelab-mcp homelab-mcp ca import \
  --db /var/lib/homelab-mcp/gateway.db \
  --id homelab-ca \
  --cert /etc/caddy/ca.crt
```

To issue client certificates locally, create a local EC P-256 signing CA with `ca init-local` (imported CAs are never marked signing). The CA private key is written with mode `0600`:

```sh
sudo -u homelab-mcp homelab-mcp ca init-local \
  --db /var/lib/homelab-mcp/gateway.db \
  --id local-ca \
  --cn "homelab-mcp-ca" \
  --cert-out /var/lib/homelab-mcp/pki/ca.crt \
  --key-out /var/lib/homelab-mcp/pki/ca.key \
  --days 3650
```

Inspect registered CAs:

```sh
sudo -u homelab-mcp homelab-mcp ca show --db /var/lib/homelab-mcp/gateway.db
```

## Publish the client CA to Caddy

Copy the CA certificate used for mTLS client verification to `/etc/caddy/ca.crt` where Caddy can read it:

```sh
sudo install -d -m 0755 /etc/caddy
sudo install -o root -g root -m 0644 /var/lib/homelab-mcp/pki/ca.crt /etc/caddy/ca.crt
sudo systemctl reload caddy
```

If you imported an existing trusted CA with `ca import`, copy that CA certificate file instead; that imported CA is trusted for verification and external CA mode only. To issue client certificates from the gateway, create a signing CA with `ca init-local` and publish `/var/lib/homelab-mcp/pki/ca.crt`.

## Bootstrap the local administrator

`bootstrap` is local-CLI-only and one-way. It refuses to run if an enabled principal with `admin:iam:manage` already exists. Create the temporary password file with `mktemp` inside the `0700` state directory `/var/lib/homelab-mcp`, run `bootstrap`, and shred the file afterwards:

```sh
PASS_FILE=$(sudo -u homelab-mcp mktemp /var/lib/homelab-mcp/admin-init.XXXXXX)
sudo -u homelab-mcp chmod 0600 "$PASS_FILE"
printf '%s\n' 'replace-with-strong-passphrase' | sudo -u homelab-mcp tee "$PASS_FILE" >/dev/null

sudo -u homelab-mcp homelab-mcp bootstrap \
  --db /var/lib/homelab-mcp/gateway.db \
  --admin-user admin \
  --admin-pass-file "$PASS_FILE" \
  --server-name homelab-mcp-gateway

sudo -u homelab-mcp shred -u "$PASS_FILE"
```

`bootstrap` hashes the password through `/usr/bin/openssl passwd -6 -stdin` so the passphrase never appears in `argv`. If you lock out the admin account later, recover locally from the host with `break-glass`:

```sh
RESET_FILE=$(sudo -u homelab-mcp mktemp /var/lib/homelab-mcp/admin-reset.XXXXXX)
sudo -u homelab-mcp chmod 0600 "$RESET_FILE"
printf '%s\n' 'replace-with-new-passphrase' | sudo -u homelab-mcp tee "$RESET_FILE" >/dev/null

sudo -u homelab-mcp homelab-mcp break-glass \
  --db /var/lib/homelab-mcp/gateway.db \
  --admin-user admin \
  --reset-pass-file "$RESET_FILE"

sudo -u homelab-mcp shred -u "$RESET_FILE"
```

### Admin actions and command-mutation lock

Gateway admin API authorization uses the canonical actions `admin:clients:manage`, `admin:certs:issue`, `admin:certs:revoke`, `admin:upstreams:manage`, `admin:iam:manage`, `admin:audit:read`, and `admin:auth:configure`. Read-only GET endpoints also accept `admin:<resource>:read` (and `admin:auth:read`); `admin:*` and `admin:<resource>:*` wildcards remain supported. Treat `admin:upstreams:manage` and `config import` (`POST /api/v1/config/import`) as host-command-equivalent permissions because they can change probes and upstream commands.

To lock command-mutating operations off regardless of the SQLite `gateway_settings.allow_command_mutations` value, set `"allow_command_mutations": false` in `/etc/homelab-mcp/gateway.json`, or update SQLite directly from the local CLI:

```sh
sudo -u homelab-mcp homelab-mcp settings set \
  --db /var/lib/homelab-mcp/gateway.db \
  --allow-command-mutations false
```

## Import configuration and modules

Validate and import an existing `ObsConfig` JSON file:

```sh
homelab-mcp config validate --file config.example.json
sudo -u homelab-mcp homelab-mcp config import \
  --db /var/lib/homelab-mcp/gateway.db \
  --file config.example.json
```

You can also manage built-in modules and external upstreams directly:

```sh
sudo -u homelab-mcp homelab-mcp module add-resolver --db /var/lib/homelab-mcp/gateway.db --name lan_dns --ip 192.0.2.1
sudo -u homelab-mcp homelab-mcp module add-prom --db /var/lib/homelab-mcp/gateway.db --name primary --ssh-target ops@192.0.2.10 --url http://127.0.0.1:9090
sudo -u homelab-mcp homelab-mcp module list --db /var/lib/homelab-mcp/gateway.db
```

## Provision an MCP client and sign its certificate

Create an agent principal, define a read-only role, assign it, and verify the effective decision with `iam evaluate`:

```sh
sudo -u homelab-mcp homelab-mcp client create \
  --db /var/lib/homelab-mcp/gateway.db \
  --id agent-observer \
  --name "Observer Agent" \
  --kind agent \
  --auth-method mtls \
  --issuer local-ca \
  --subject "spiffe://example.internal/agent/observer"

sudo -u homelab-mcp homelab-mcp role create \
  --db /var/lib/homelab-mcp/gateway.db \
  --id role-observer \
  --description "Read-only observability tools" \
  --max-output-bytes 32768 \
  --max-timeout 15

sudo -u homelab-mcp homelab-mcp role grant \
  --db /var/lib/homelab-mcp/gateway.db \
  --role role-observer \
  --action "tool:dns_probe"

sudo -u homelab-mcp homelab-mcp role assign \
  --db /var/lib/homelab-mcp/gateway.db \
  --principal agent-observer \
  --role role-observer

sudo -u homelab-mcp homelab-mcp iam evaluate \
  --db /var/lib/homelab-mcp/gateway.db \
  --principal agent-observer \
  --action "tool:dns_probe" \
  --plane mcp \
  --json
```

Generate a key and CSR on the client machine so the client private key never leaves that host:

```sh
openssl ecparam -name prime256v1 -genkey -noout -out observer.key
chmod 0600 observer.key
openssl req -new -key observer.key -subj "/CN=observer" -out observer.csr
```

Sign the CSR on the gateway host. `cert sign-csr` verifies proof of possession, enforces minimum key strength, strips CSR-requested extensions, and records metadata in SQLite without storing any client private key:

```sh
sudo -u homelab-mcp homelab-mcp cert sign-csr \
  --db /var/lib/homelab-mcp/gateway.db \
  --principal agent-observer \
  --csr /tmp/observer.csr \
  --ca-cert /var/lib/homelab-mcp/pki/ca.crt \
  --ca-key /var/lib/homelab-mcp/pki/ca.key \
  --cn observer \
  --san-uri "spiffe://example.internal/agent/observer" \
  --days 90 \
  --out /tmp/observer.crt
```

To revoke a compromised certificate and export a refreshed CRL:

```sh
sudo -u homelab-mcp homelab-mcp cert revoke \
  --db /var/lib/homelab-mcp/gateway.db \
  --cert-id cert-0123456789abcdef \
  --reason key_compromise

sudo -u homelab-mcp homelab-mcp ca crl \
  --db /var/lib/homelab-mcp/gateway.db \
  --ca-cert /var/lib/homelab-mcp/pki/ca.crt \
  --ca-key /var/lib/homelab-mcp/pki/ca.key \
  --crl-number 1 \
  --out /etc/caddy/ca.crl.pem
```

## Configure systemd and Caddy

1. Install the gateway config as `0600` `/etc/homelab-mcp/gateway.json` owned by `homelab-mcp`, starting from [`config.gateway.example.json`](../config.gateway.example.json):

```sh
sudo install -o homelab-mcp -g homelab-mcp -m 0600 \
  config.gateway.example.json /etc/homelab-mcp/gateway.json
```

2. Generate a raw shared proxy secret in `/etc/homelab-mcp/proxy-secret` with mode `0600` owned by `homelab-mcp`:

```sh
sudo sh -c 'umask 077; openssl rand -hex 32 > /etc/homelab-mcp/proxy-secret'
sudo chown homelab-mcp:homelab-mcp /etc/homelab-mcp/proxy-secret
sudo chmod 0600 /etc/homelab-mcp/proxy-secret
```

3. Install [`ops/homelab-mcp.service`](homelab-mcp.service):

```sh
sudo install -m 0644 ops/homelab-mcp.service /etc/systemd/system/homelab-mcp.service
sudo systemctl daemon-reload
sudo systemctl enable --now homelab-mcp.service
```

4. Adapt [`ops/Caddyfile.example`](Caddyfile.example) for your internal hostnames. Set `PROXY_SECRET` in Caddy's environment to the exact contents of `/etc/homelab-mcp/proxy-secret` through a `0600` systemd environment drop-in. Keep `mcp.example.internal` and `admin-mcp.example.internal` on separate virtual hosts so client-certificate traffic and browser admin sessions never share a route.

## Privilege separation

The gateway process loads the CA signing key and opens `gateway.db`. Prefer an external CA such as `step-ca` so the CA private key never resides on the gateway host. If you keep a local CA, isolate upstream MCP worker processes under a distinct unprivileged UID with no filesystem access to `/var/lib/homelab-mcp/pki/ca.key` or `/var/lib/homelab-mcp/gateway.db`. Keep `/var/lib/homelab-mcp` and `/var/lib/homelab-mcp/pki` at mode `0700` owned by `homelab-mcp`.

## Connect an MCP client

On the workstation or agent host, keep the client private key at mode `0600` and configure your MCP client to spawn `homelab-mcp connect`:

```sh
homelab-mcp connect \
  --url https://mcp.example.internal/mcp \
  --cert ~/.config/homelab-mcp/observer.crt \
  --key ~/.config/homelab-mcp/observer.key \
  --ca ~/.config/homelab-mcp/ca.crt \
  --timeout 30
```

`homelab-mcp connect` checks that the key file has no group or world permission bits and bridges newline-delimited JSON-RPC over stdio to the remote mTLS endpoint using `/usr/bin/curl`.

## Backup and restore

Run backup commands as the service user `homelab-mcp` so files stay owned by that user with private modes.

### Back up SQLite state and CA key material

Create a consistent `0600` SQLite snapshot by checkpointing the WAL under an immediate write guard, then copy the CA certificate and private key alongside it:

```sh
sudo -u homelab-mcp install -d -m 0700 /var/lib/homelab-mcp/backups /var/lib/homelab-mcp/backups/pki
sudo -u homelab-mcp homelab-mcp backup \
  --db /var/lib/homelab-mcp/gateway.db \
  --out /var/lib/homelab-mcp/backups/gateway-2026-12-28.db
sudo -u homelab-mcp cp -p /var/lib/homelab-mcp/pki/ca.crt /var/lib/homelab-mcp/backups/pki/ca-2026-12-28.crt
sudo -u homelab-mcp cp -p /var/lib/homelab-mcp/pki/ca.key /var/lib/homelab-mcp/backups/pki/ca-2026-12-28.key
sudo -u homelab-mcp chmod 0600 /var/lib/homelab-mcp/backups/gateway-2026-12-28.db /var/lib/homelab-mcp/backups/pki/ca-2026-12-28.key
```

Verify the CA certificate and key match, then record checksums for the backup set:

```sh
sudo -u homelab-mcp sh -c '
  cert_pub=$(openssl x509 -in /var/lib/homelab-mcp/pki/ca.crt -pubkey -noout | openssl pkey -pubin -outform DER | sha256sum)
  key_pub=$(openssl pkey -in /var/lib/homelab-mcp/pki/ca.key -pubout -outform DER | sha256sum)
  [ "$cert_pub" = "$key_pub" ] || { echo "CA certificate and key do not match" >&2; exit 1; }
  sha256sum /var/lib/homelab-mcp/backups/gateway-2026-12-28.db \
    /var/lib/homelab-mcp/backups/pki/ca-2026-12-28.crt \
    /var/lib/homelab-mcp/backups/pki/ca-2026-12-28.key \
    > /var/lib/homelab-mcp/backups/SHA256SUMS-2026-12-28
  chmod 0600 /var/lib/homelab-mcp/backups/SHA256SUMS-2026-12-28
'
```

### Restore a backup

1. Stop the service with `sudo systemctl stop homelab-mcp.service`.
2. Verify the backup checksums as `homelab-mcp`:

```sh
sudo -u homelab-mcp sh -c 'cd /var/lib/homelab-mcp/backups && sha256sum -c SHA256SUMS-2026-12-28'
```

3. Remove any stale `-wal` and `-shm` sidecar files alongside `/var/lib/homelab-mcp/gateway.db`.
4. Copy the backup SQLite file into place with owner `homelab-mcp:homelab-mcp` and mode `0600`.
5. Restore the CA files into `/var/lib/homelab-mcp/pki/` as `homelab-mcp:homelab-mcp`, keeping `ca.key` at mode `0600` and `ca.crt` at mode `0644`, then verify the restored certificate and key match with the `cert_pub`/`key_pub` check above.
6. Start the service with `sudo systemctl start homelab-mcp.service` and verify state with `sudo -u homelab-mcp homelab-mcp audit list --db /var/lib/homelab-mcp/gateway.db`.
