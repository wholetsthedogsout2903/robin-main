# Deploying Robin (bta) to Google Cloud

One VM runs `bta serve`: a single process with SQLite and Chromium, as the build instructions require. Nothing is
reachable from the internet. You reach the UI through an SSH tunnel over Google's Identity-Aware Proxy (IAP).

| File | What it is |
|---|---|
| `terraform/` | The infrastructure: its own network, Cloud NAT for outbound traffic, the VM (no external IP), a data disk, the VM's service account, and a private bucket that carries the code |
| `install.sh` | Installs the app on Debian 12: uv, the dependencies, Chromium, a virtual display (Xvfb) for sites that block headless browsers, and a systemd service. The VM runs it at every boot |
| `package.sh` | Packs the committed code (`git archive HEAD`) into `build/robin.tar.gz`. `data/`, `.venv` and anything uncommitted never go in |
| `test-install.sh` | Runs `install.sh` in a throwaway Debian 12 container and checks the UI answers |

What it creates, all named with the `name` prefix (default `robin`):
- **Network:** a VPC and subnet, a firewall rule allowing SSH only from IAP's range, and a Cloud Router with NAT.
- **VM:** an `e2-standard-2` running Debian 12, with Shielded VM secure boot and OS Login, plus a 20 GB data disk at `/opt/robin/data` (`BTA_DATA_DIR`).
- **Service account:** with `aiplatform.user` and `logging.logWriter`, plus read access to the code bucket and, if set, the Gemini key's secret.

It also turns on the APIs it needs. They're left on at teardown, since other things in the project may use them.

## Test it without a cloud account

```bash
cd infra/terraform
terraform init -backend=false
terraform fmt -check -recursive && terraform validate
terraform test                 # mocked Google provider: checks nothing is public and the VM's access is minimal
cd .. && ./test-install.sh     # needs Docker; about 5 minutes; removes its container and image afterwards
```

## Deploy

Prerequisites: Terraform 1.7+, the gcloud CLI, a GCP project with billing, and an account that can create the
resources above (Owner on a test project is simplest).

```bash
gcloud auth login && gcloud auth application-default login
./infra/package.sh                                   # after committing what you want deployed
cd infra/terraform
terraform init
terraform apply -var project=<project-id> -var 'ssh_members=["user:<you@example.com>"]'
```

The models default to Vertex AI in the same project, through the VM's service account. To use a Gemini API key
instead, store the key in Secret Manager yourself, so it never enters Terraform state, then apply with it:

```bash
printf '%s' "$GEMINI_API_KEY" | gcloud secrets create robin-gemini-key --data-file=- --project <project-id>
terraform apply -var project=<project-id> -var model_provider=gemini-api -var gemini_api_key_secret=robin-gemini-key ...
```

First boot takes about 5 minutes (packages and Chromium). Then open the tunnel, using the command `terraform output tunnel_command` prints, and go to http://127.0.0.1:8000:

```bash
$(terraform output -raw tunnel_command)
```

Check on the VM with `gcloud compute ssh robin --tunnel-through-iap`, then `sudo journalctl -u robin -f` for the
app and `sudo journalctl -u google-startup-scripts` for the install.

**First-time setup on the VM:** connect logins, Google and Twilio as the main README describes, by running the
same `bta` commands over SSH. To move an existing install's knowledge and files, download them from its Admin screen
and import them on the new one's (`bta import`, BK-8). For Google sign-in, copy the Web OAuth client JSON to
`/opt/robin/data/google_sign_in_client.json`. Run `bta` commands as the app's user:

```bash
sudo -u robin env BTA_DATA_DIR=/opt/robin/data /usr/local/bin/uv run --no-sync --project /opt/robin/app bta ...
```

**Deploying a new version:** commit, run `./infra/package.sh`, then `terraform apply` again. The archive's name
changes with its contents, so the VM's startup script changes and Terraform replaces the VM. The data disk is kept.

## Tear down

```bash
cd infra/terraform
terraform destroy -var project=<project-id>
```

This deletes everything above, **including the data disk**: runs, files, saved logins and the secrets store. Copy
`/opt/robin/data` off the VM first if you need it. Delete the `robin-gemini-key` secret yourself if you made one.
