# Free VM snatcher (Oracle Cloud)

The free shapes are often full. The console closes its "Create instance" form.
This script asks Oracle for the free VM every 25 seconds until capacity opens.
If Oracle says too many requests (429), the script prints it and cools down:
60 s, then 120 s, and so on up to 600 s. A normal answer resets the wait to 25 s.

It runs **on your own PC**. There is no server to rent and nothing to install
on Oracle.

It tries, in this order:

| Shape | Size | Type |
| --- | --- | --- |
| `VM.Standard.A1.Flex` | 2 OCPU / 12 GB | Arm, Always Free |
| `VM.Standard.A1.Flex` | 1 OCPU / 6 GB | Arm, Always Free |
| `VM.Standard.E2.1.Micro` | 1/8 OCPU / 1 GB | AMD, Always Free |

## 1. Install the OCI Python library

```bash
python -m pip install oci
```

`python --version` must show 3.8 or newer.

## 2. Make an API key in the Oracle console

1. Top right, click your profile picture → **My profile**.
2. Open **Resources → API keys** → **Add API key**.
3. Choose **Generate API key pair** → **Download private key**.
   The file is like `oci_api_key.pem`.
4. Click **Add**.
5. The console shows **Configuration File Preview**. Copy that text, or copy
   the values by hand into the config below.

Put the files here (Windows paths):

```
C:\Users\Admin\.oci\oci_api_key.pem     <- the downloaded private key
C:\Users\Admin\.oci\config             <- text file, no extension
```

The config file looks like this. Use your own values from the preview:

```
[DEFAULT]
user=ocid1.user.oc1..aaaa...
fingerprint=aa:bb:cc:...
tenancy=ocid1.tenancy.oc1..aaaa...
region=ap-mumbai-1
key_file=C:\Users\Admin\.oci\oci_api_key.pem
```

Keep the private key secret. Never put it in the project or in git.

## 3. Check the key works

```bash
python -c "import oci; c=oci.config.from_file(); print(oci.identity.IdentityClient(c).list_region_subscriptions(c['tenancy']).data[0].region_name)"
```

It must print your region, for example `ap-mumbai-1`.

## 4. Run the snatcher

From the top of this project, in Git Bash:

```bash
python snatch.py
```

It prints one line per try. Leave it open. You can keep using the PC.
Ctrl+C stops it.

The SSH public key is `~/.ssh/lankaedu_oracle.pub` by default. Use another one
with `--pubkey`:

```bash
python snatch.py --pubkey ~/.ssh/lankaedu_oracle.pub
```

When it wins, it prints:

```
created: lankaedu-api (VM.Standard.A1.Flex 2 OCPU / 12 GB)
waiting for the instance to be RUNNING ...
public IP: 129.150.1.2
```

## 5. After it wins

1. Reserve the IP: instance page → **Primary VNIC** → **Public IPv4** →
   **Edit** → **Reserved public IP address**.
2. Open port 5000 in the subnet security list (TCP, `0.0.0.0/0`).
3. Send the public IP to me.

## Run it on GitHub Actions (runs without your PC)

The workflow `.github/workflows/oracle-snatch.yml` starts the script every
15 minutes. Each run keeps trying for 10 minutes, about one try a minute.
It stops by itself once an instance named `lankaedu-api` exists.

Add these **repository secrets**: on GitHub open the repo → **Settings** →
**Secrets and variables** → **Actions** → **New repository secret**.

| Secret | Value |
| --- | --- |
| `OCI_USER` | the `user=` line from your `~/.oci/config` |
| `OCI_FINGERPRINT` | the `fingerprint=` line |
| `OCI_TENANCY` | the `tenancy=` line |
| `OCI_REGION` | `ap-mumbai-1` |
| `OCI_KEY` | the full text of the private key file, `-----BEGIN ...-----` to `-----END ...-----` |
| `OCI_SSH_PUBKEY` | the full text of `~/.ssh/lankaedu_oracle.pub` (one line) |

Then open the repo → **Actions** → **oracle-snatch** → **Run workflow** to try
once right away. After that it runs every 15 minutes by itself.

When it wins, open the workflow run log. The last line shows the public IP.

To stop it: repo → **Actions** → **oracle-snatch** → the three dots →
**Disable workflow**. Do this after you have the VM.

## Options

| Flag | Default | Meaning |
| --- | --- | --- |
| `--name` | `lankaedu-api` | instance name |
| `--subnet` | `lankaedu-public-subnet` | subnet display name |
| `--pubkey` | `~/.ssh/lankaedu_oracle.pub` | SSH public key file |
| `--config` | `~/.oci/config` | OCI config file |
| `--once` | off | one round only, then stop |
| `--minutes` | `0` | keep trying this many minutes (`0` = forever) |

## Notes

- The Arm image is chosen automatically (aarch64 Ubuntu 24.04).
- A failed launch call takes about 60 to 100 seconds. One round is roughly
  3 calls and 2 minutes of waiting, well under the API rate limit.
- If Oracle says `LimitExceeded`, you already have an instance using the free
  allowance. Stop and check **Compute → Instances**.
- Keep an eye on the amount: Always Free resources stay free. Do not raise
  the OCPU or memory above the table above.
