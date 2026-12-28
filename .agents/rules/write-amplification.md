# Hard Rule — No Write Amplification

**No loop, daemon, or collector may churn disks on a fixed interval.**

* **Stay purely request-driven:** this MCP server is a stdio binary spawned on
  demand. Do not add background polling loops, periodic cache files, or
  persistent disk logs.
* **Never poll with a container runtime client** (`podman exec/ps/inspect`,
  `docker exec/ps`) inside a timed loop.
* **Bound every output:** cap subprocess output and MCP responses
  (`max_output_bytes`, `max_message_bytes`) and never write unbounded logs.
