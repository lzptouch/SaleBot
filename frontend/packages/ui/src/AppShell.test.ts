import { describe, expect, it } from "vitest";
import { filterSectionsByPermission, isNavItemActive, type NavSection } from "./AppShell";

describe("AppShell 导航激活与权限过滤", () => {
  it("区分同一路径下不同 domain 查询参数的菜单项", () => {
    expect(isNavItemActive("/conversations", "?domain=service", "/conversations?domain=service")).toBe(true);
    expect(isNavItemActive("/conversations", "?domain=sales", "/conversations?domain=service")).toBe(false);
    expect(isNavItemActive("/conversations", "?domain=service", "/conversations?domain=sales")).toBe(false);
  });

  it("无 domain 参数的菜单在带 domain 时不误高亮", () => {
    expect(isNavItemActive("/dashboard", "", "/dashboard")).toBe(true);
    expect(isNavItemActive("/", "", "/")).toBe(true);
    expect(isNavItemActive("/conversations", "?domain=service", "/conversations")).toBe(false);
    expect(isNavItemActive("/conversations", "", "/conversations")).toBe(true);
  });

  it("按权限过滤菜单项并隐藏空分组，未加载权限时保持可见", () => {
    const sections: NavSection[] = [
      { key: "service", title: "客服服务", items: [{ to: "/tickets", label: "工单", permission: "ticket:read" }] },
      { key: "sales", title: "销售服务", items: [{ to: "/candidates", label: "候选", permission: "candidate:read" }] },
      { key: "me", items: [{ to: "/profile", label: "资料" }] },
    ];
    const filtered = filterSectionsByPermission(sections, ["ticket:read"]);
    expect(filtered.map((s) => s.key)).toEqual(["service", "me"]);
    expect(filterSectionsByPermission(sections, undefined)).toHaveLength(3);
  });
});
