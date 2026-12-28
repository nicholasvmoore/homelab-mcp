# Secrets & Public Sanitation — No Secrets or Personal Data Ever

This repository is **public** and must contain **NO secrets and NO private
infrastructure details**: no passwords, tokens, API keys, private keys,
personal usernames, private domains, RFC 1918 LAN IPs, or Tailscale `100.64/10`
addresses.

* Use only RFC 5737 / RFC 2606 documentation addresses (`192.0.2.0/24`,
  `198.51.100.0/24`, `203.0.113.0/24`, `example.internal`) in tests, docs, and
  `config.example.json`.
* Real `config.json` files live outside the repository with `0600` permissions.
* Never print secret values into chat, issues, PRs, or logs.
* Before every commit, scan staged changes:
  ```bash
  git diff --cached
  git grep -IEni "password|passwd|secret|token|BEGIN.*PRIVATE KEY"
  ```
