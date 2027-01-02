import { useEffect, useState } from "react";
import { api } from "@salebot/api-client";
import { asItems, Button, Card, Feedback, Field, Input, Json, LoadingError, Page, RecordTable, Textarea, time, useAction, useResource,  type Data } from "@salebot/ui";
export function ConfigsPage() {
  const resource = useResource<Data[]>("/admin/configs");
  const action = useAction();
  const [selected, setSelected] = useState<Data | null>(null);
  const [value, setValue] = useState("");
  const [version, setVersion] = useState("");
  const configKey = selected?.key || selected?.config_key || "";
  useEffect(() => { if (selected) { setValue(String(selected.value ?? selected.config_value ?? "")); setVersion(String(selected.version ?? "")); } }, [configKey]);
  async function save() { if (!selected || !configKey) return; const numericVersion = Number(version); const result = await action.run(() => api.put(`/admin/configs/${encodeURIComponent(configKey)}`, { value, version: Number.isNaN(numericVersion) || version === "" ? version : numericVersion }), `配置 ${configKey} 已更新`); if (result) { await resource.reload(); setSelected(null); } }
  return <Page title="动态配置" description="按当前版本更新配置，避免并发覆盖" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}>
    <Feedback error={action.error} message={action.message} /><Card title="配置列表"><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <RecordTable items={asItems(resource.data)} columns={[{ key: "key", label: "配置键", render: (row) => <span style={{ whiteSpace: "nowrap" }}>{row.key || row.config_key}</span> }, { key: "value", label: "当前值", render: (row) => { const raw = row.value ?? row.config_value; if (typeof raw === "string" && /^[\[{]/.test(raw.trim())) { try { return <Json value={JSON.parse(raw)} compact />; } catch { return raw; } } return raw; } }, { key: "version", label: "版本", render: (row) => <span style={{ whiteSpace: "nowrap" }}>{row.version}</span> }, { key: "description", label: "说明" }, { key: "updated_at", label: "更新时间", render: (row) => time(row.updated_at) }]} onOpen={setSelected} openLabel="编辑" />}</Card>
    {selected && <Card title={`编辑 ${configKey}`}><Field label="配置值"><Textarea value={value} onChange={(e) => setValue(e.target.value)} /></Field><Field label="当前版本（乐观锁）"><Input value={version} onChange={(e) => setVersion(e.target.value)} required /></Field><div className="toolbar"><Button disabled={action.busy || version === ""} onClick={() => void save()}>保存配置</Button><Button variant="secondary" onClick={() => setSelected(null)}>取消</Button></div></Card>}
  </Page>;
}
