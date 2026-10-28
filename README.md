# FULLSTACKS Add-on for FortiEDR

`SA-FortiEDR_fs` collects data from the FortiEDR API into Splunk. It is built with the Splunk Universal Configuration Console (UCC) framework.

## Data inputs

| Input | Splunk sourcetype |
| --- | --- |
| Aggregators | `FortiEDR:Aggregators` |
| Cores | `FortiEDR:Cores` |
| Events | `FortiEDR:Events` |
| Exceptions | `FortiEDR:Exceptions` |
| Inventory (collectors) | `FortiEDR:Inventory` |
| Repositories | `FortiEDR:Repositories` |
| System Summary | `FortiEDR:System` |

## Configuration

1. Install the packaged add-on in Splunk. The Splunk instance running the inputs needs network access to your FortiEDR API.
2. Open **Configuration → Accounts** and add your FortiEDR hostname, API username, password, and a comma-separated list of organizations (for example, `org1,org2`). The password is stored encrypted.
3. Open **Inputs** and create the inputs you need. Select an account, destination index, and polling interval. The default interval is **300 seconds**; supported values range from 60 to 86,400 seconds.
4. For Events and Exceptions, optionally set a start date in `YYYY-MM-DD` format. The default lookback is 30 days when no checkpoint or start date is available.

Adjust the log level under **Configuration → Logging** when troubleshooting.

## Development

Use Python **3.13+** and `uv`. From the repository root, install the project and development dependencies:

```bash
uv sync --group dev
```

The UCC configuration is in `SA-FortiEDR_fs/globalConfig.json`; API and input code lives in `SA-FortiEDR_fs/package/bin/`. GitHub Actions builds pull-request preview artifacts and creates releases from `main`.

## License

[Apache License 2.0](LICENSE).
