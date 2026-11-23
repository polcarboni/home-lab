# Grafana dashboards (provisioned by `monitoring.yml`)

Every `*.json` here is installed on the monitoring server into the Grafana
folder **Lab** (read-only in the UI: change the file here, then re-run the playbook).

| File | Source | Licence |
|---|---|---|
| `node-exporter-full.json` | "Node Exporter Full" by rfmoz, [grafana.com/dashboards/1860](https://grafana.com/grafana/dashboards/1860), revision 46 (2026-10-31), unmodified (re-indented) | Apache 2.0, [rfmoz/grafana-dashboards](https://github.com/rfmoz/grafana-dashboards) |
| `lab-updates.json` | Own: pending updates and reboot required per host ([ADR 0010](../../../../docs/adr/0010-automatic-security-updates.md)) | Own work |

Update to a newer revision:

```bash
curl -sSL -o node-exporter-full.json https://grafana.com/api/dashboards/1860/revisions/<rev>/download
```

then update the revision in this table.
