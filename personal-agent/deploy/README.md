# HARU EC2 private deployment

This is a fresh-host deployment candidate, not a merge of all parallel PRs.
Use a reviewed commit on the OSS branch. Do not overwrite an existing deployment.
The target is a 2 GB Linux host; no LLM weights are installed or downloaded.
The baseline server runs using only the Python standard library.

1. From the existing EC2 Instance Connect terminal, install git and Python if absent:
   `sudo dnf install -y git python3`.
2. Use an authorized read-only GitHub deploy key. Never transmit the private key
   to ChatGPT or store it in the repository. Clone as ec2-user using verified
   GitHub SSH host keys. Check out the reviewed full commit SHA.
3. Run `sudo bash personal-agent/deploy/install-ec2.sh <reviewed-full-commit-sha>`.
4. Check `sudo systemctl status haru --no-pager` and
   `sudo journalctl -u haru -n 30 --no-pager` (redact secrets before sharing).
5. Verify the service remains bound to 127.0.0.1 and no new AWS ingress
   was opened. Use an authenticated SSH tunnel or a separately reviewed
   private network to reach it. Never expose its plaintext HTTP endpoint publicly.

Persistent DB and attachments: /var/lib/haru.
Root-only generated settings: /etc/haru/haru.env.
Service unit: /etc/systemd/system/haru.service.
No automated git pull or arbitrary command worker is enabled.
The script refuses existing deployment and partial installs; inspect and
recover explicitly, do not remove data to force a retry.

A successful health response demonstrates server reachability, not model
readiness. A 2 GB EC2 machine cannot be assumed to run heavy models or all
100 OSS components. Keep the Mac/model worker separate, connect only
after authentication, private routing, egress review and live test.
No paid API calls, extra cloud resources, or public ingress are created.
CI verifies scripts and temporary HTTP server, not an actual systemd/EC2 deployment.
