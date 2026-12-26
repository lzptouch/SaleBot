import { useEffect, useState } from "react";
import { api } from "@salebot/api-client";
import { Button, Card } from "@salebot/ui";
import { ActionForm, asItems, Data, Feedback, LoadingError, Page, RecordTable, useAction, useResource } from "@salebot/ui";

export default function RolesPage() {
  const rolesResource = useResource<Data[]>("/admin/roles");
  const permissionsResource = useResource<Data[]>("/admin/permissions");
  const [selected, setSelected] = useState<Data | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const action = useAction();
  useEffect(() => { setCodes(selected?.permissions || []); }, [selected?.code]);
  async function savePermissions() {
    if (!selected) return;
    const result = await action.run(() => api.put(`/admin/roles/${encodeURIComponent(selected.code)}/permissions`, { permissions: codes }), `角色 ${selected.code} 的权限已更新`);
    if (result) { await rolesResource.reload(); setSelected(null); }
  }
  return <Page title="角色与权限" description="创建自定义角色并维护角色权限集合">
    <ActionForm title="创建角色" fields={[{ name: "code", label: "角色编码", required: true, placeholder: "例如 auditor" }, { name: "name", label: "角色名称", required: true }, { name: "description", label: "角色说明", type: "textarea" }]} onSubmit={(values) => api.post("/admin/roles", values)} onSuccess={() => rolesResource.reload()} />
    <Card title="角色列表"><LoadingError loading={rolesResource.loading} error={rolesResource.error} />{!rolesResource.loading && !rolesResource.error && <RecordTable items={asItems(rolesResource.data)} columns={[{ key: "code", label: "编码" }, { key: "name", label: "名称" }, { key: "description", label: "说明" }, { key: "permissions", label: "权限", render: (row) => (row.permissions || []).join("、") || "无" }]} onOpen={setSelected} openLabel="配置权限" />}</Card>
    <Card title="权限目录"><LoadingError loading={permissionsResource.loading} error={permissionsResource.error} />{!permissionsResource.loading && !permissionsResource.error && <div className="permission-grid">{asItems(permissionsResource.data).map((permission) => <span key={permission.code} title={permission.description}><code>{permission.code}</code> · {permission.name || permission.description || "权限"}</span>)}</div>}</Card>
    {selected && <Card title={`配置 ${selected.name || selected.code} 的权限`}><Feedback error={action.error} message={action.message} /><div className="permission-grid">{asItems(permissionsResource.data).map((permission) => <label key={permission.code}><input type="checkbox" checked={codes.includes(permission.code)} onChange={() => setCodes(codes.includes(permission.code) ? codes.filter((code) => code !== permission.code) : [...codes, permission.code])} />{permission.code}</label>)}</div><div className="toolbar"><Button disabled={action.busy} onClick={() => void savePermissions()}>保存权限</Button><Button variant="secondary" onClick={() => setSelected(null)}>取消</Button></div></Card>}
  </Page>;
}
