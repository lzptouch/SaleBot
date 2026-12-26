import { useMemo, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { NavIcon, type NavIconName } from "./icons";

export type NavItem = {
  to: string;
  label: string;
  icon?: NavIconName | string;
  permission?: string;
  badge?: number | string;
};

export type NavSection = {
  key: string;
  title?: string;
  items: NavItem[];
  collapsible?: boolean;
  defaultOpen?: boolean;
};

/** 支持带查询参数的菜单激活判断（如 /conversations?domain=service 与 ?domain=sales 互不串亮）。 */
export function isNavItemActive(pathname: string, search: string, target: string): boolean {
  const [targetPath, targetQuery = ""] = target.split("?");
  const currentParams = new URLSearchParams(search);
  const targetParams = new URLSearchParams(targetQuery);
  const domain = targetParams.get("domain");
  if (domain !== null) {
    return pathname === targetPath && currentParams.get("domain") === domain;
  }
  if (pathname !== targetPath) return false;
  if (targetPath === "/") return true;
  // 同一路径无 domain 参数时，若当前带有 domain 参数则不高亮无参数项
  if (currentParams.get("domain") && !targetQuery) return false;
  return true;
}

/** 按细粒度权限过滤菜单；未声明 permission 或权限列表未加载时保持可见，空分组整体隐藏。 */
export function filterSectionsByPermission(sections: NavSection[], permissions?: string[]): NavSection[] {
  return sections
    .map((section) => ({
      ...section,
      items: section.items.filter((item) => !item.permission || !permissions || permissions.includes(item.permission)),
    }))
    .filter((section) => section.items.length > 0);
}

export function NavLinkItem({ item }: { item: NavItem }) {
  const location = useLocation();
  const active = isNavItemActive(location.pathname, location.search, item.to);
  return (
    <Link to={item.to} className={active ? "active" : ""} aria-current={active ? "page" : undefined} aria-label={item.label}>
      <NavIcon name={item.icon} />
      <span className="sb-nav-label">{item.label}</span>
      {item.badge !== undefined && item.badge !== "" && <span className="sb-nav-badge" aria-hidden="true">{item.badge}</span>}
    </Link>
  );
}

function NavGroup({ section }: { section: NavSection }) {
  const location = useLocation();
  const [open, setOpen] = useState(section.defaultOpen ?? true);
  const hasActive = section.items.some((item) => isNavItemActive(location.pathname, location.search, item.to));
  const expanded = section.collapsible ? open || hasActive : true;
  return (
    <div className={`sb-nav-group ${expanded ? "open" : "collapsed"}`}>
      {section.title && (
        section.collapsible ? (
          <button type="button" className="sb-nav-group-title sb-nav-group-toggle" aria-expanded={expanded} onClick={() => setOpen((v) => !v)}>
            <span>{section.title}</span>
            <span className="sb-nav-caret" aria-hidden="true">▾</span>
          </button>
        ) : (
          <div className="sb-nav-group-title">{section.title}</div>
        )
      )}
      {expanded && (
        <div className="sb-nav-group-items">
          {section.items.map((item) => <NavLinkItem key={`${item.to}:${item.label}`} item={item} />)}
        </div>
      )}
    </div>
  );
}

export function AppShell({
  brand,
  nav,
  sections,
  permissions,
  children,
  account,
  onLogout,
  actions,
}: {
  brand: string;
  nav?: NavItem[];
  sections?: NavSection[];
  permissions?: string[];
  children: ReactNode;
  account?: string;
  onLogout?: () => void;
  actions?: ReactNode;
}) {
  const visibleSections = useMemo(() => {
    if (sections) return filterSectionsByPermission(sections, permissions);
    if (nav) return filterSectionsByPermission([{ key: "default", items: nav, defaultOpen: true }], permissions);
    return [];
  }, [sections, nav, permissions]);
  return (
    <div className="sb-shell">
      <aside className="sb-sidebar">
        <div className="sb-brand">{brand}</div>
        <nav aria-label="主导航">
          {visibleSections.map((section) => <NavGroup key={section.key} section={section} />)}
        </nav>
        <div className="sb-account">
          {account}
          {actions && <div style={{ margin: "6px 0" }}>{actions}</div>}
          <br />
          {onLogout && <button className="sb-link" onClick={onLogout}>退出登录</button>}
        </div>
      </aside>
      <main className="sb-main">{children}</main>
    </div>
  );
}
