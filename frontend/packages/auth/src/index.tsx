import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "@salebot/api-client";
import { Button, Field, Input, Spinner } from "@salebot/ui";

export type Account = {
  permissions?: string[];
  id: string;
  username: string;
  display_name: string;
  email?: string;
  phone?: string;
  roles: string[];
  primary_role: string;
  status: number;
  work_no?: string;
  mfa_enabled?: boolean;
};

type AuthContextValue = {
  account: Account | null;
  permissions: string[];
  loading: boolean;
  restricted: boolean;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [account, setAccount] = useState<Account | null>(null);
  const [permissions, setPermissions] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [restricted, setRestricted] = useState(false);
  const navigate = useNavigate();

  async function refresh() {
    try {
      const data = await api.get<{ account: Account; permissions: string[]; restricted: boolean }>("/auth/me");
      setAccount(data.account);
      setPermissions(data.permissions);
      setRestricted(data.restricted);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setAccount(null);
        setPermissions([]);
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
    const onUnauthorized = () => {
      setAccount(null);
      setLoading(false);
    };
    window.addEventListener("salebot:unauthorized", onUnauthorized);
    return () => window.removeEventListener("salebot:unauthorized", onUnauthorized);
  }, []);

  const value = useMemo(() => ({
    account, permissions, loading, restricted, refresh,
    logout: async () => {
      await api.post("/auth/logout", {}).catch(() => undefined);
      setAccount(null);
      navigate("/login");
    },
  }), [account, permissions, loading, restricted]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}

export function RequireRole({ roles, children }: { roles: string[]; children: ReactNode }) {
  const { account, loading, restricted } = useAuth();
  const location = useLocation();
  if (loading) return <Spinner />;
  if (!account) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname)}`} replace />;
  if (restricted && location.pathname !== "/mfa") return <Navigate to="/mfa" replace />;
  if (!roles.some((role) => account.roles.includes(role))) {
    return <div className="sb-card"><h2>当前账号无此端权限</h2><p>当前角色：{account.roles.join("、")}。请切换账号后重新登录。</p></div>;
  }
  return children;
}

export function LoginPage({ title, onSuccess }: { title: string; onSuccess?: (landing: string, restricted: boolean) => void }) {
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [needMfa, setNeedMfa] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const { refresh } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      const data = await api.post<{ landing: string; restricted: boolean }>("/auth/login", { identifier, password, mfa_code: mfaCode });
      await refresh();
      if (data.restricted) {
        navigate("/mfa");
      } else {
        const next = new URLSearchParams(location.search).get("next");
        navigate(next || "/");
      }
      onSuccess?.(data.landing, data.restricted);
    } catch (err) {
      if (err instanceof ApiError && err.code === "AUTH_MFA_REQUIRED") setNeedMfa(true);
      setError(err instanceof Error ? err.message : "登录失败");
    } finally {
      setSubmitting(false);
    }
  }

  return <div className="sb-login-wrap"><div className="sb-login-shell">
    <div className="sb-login-hero">
      <div><div style={{ fontSize: 18, fontWeight: 800, marginBottom: 28 }}>SaleBot</div><h2>销售与客服一体化<br />让每一次对话都可信赖</h2><p>AI 生成、合规审查、人工复核与幂等投递，覆盖商品销售与售后服务全链路。</p></div>
      <div className="sb-login-points"><span><i />多厂商 LLM 网关与真流式响应</span><span><i />六阶段销售推进与候选人工审核</span><span><i />外部知识库检索与多模态图片理解</span></div>
    </div>
    <div className="sb-login-form"><h1>{title}</h1><p className="sb-muted" style={{ marginBottom: 22 }}>使用账号、邮箱或手机号登录</p>{error && <div className="sb-error">{error}</div>}<form onSubmit={submit}><Field label="账号"><Input autoFocus value={identifier} onChange={(event) => setIdentifier(event.target.value)} placeholder="user01 / agent01 / reviewer01 / admin" /></Field><Field label="密码"><Input type="password" value={password} onChange={(event) => setPassword(event.target.value)} /></Field>{needMfa && <Field label="MFA 动态验证码"><Input value={mfaCode} onChange={(event) => setMfaCode(event.target.value)} placeholder="6 位数字" /></Field>}<Button type="submit" disabled={submitting}>{submitting ? "登录中…" : "登录"}</Button></form></div>
  </div></div>;
}

export function MfaPage() {
  const [secret, setSecret] = useState("");
  const [codes, setCodes] = useState<string[]>([]);
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const { refresh } = useAuth();
  const navigate = useNavigate();

  async function enroll() {
    const data = await api.post<{ secret: string; recovery_codes: string[] }>("/auth/mfa/enroll", {});
    setSecret(data.secret);
    setCodes(data.recovery_codes);
  }

  useEffect(() => { void enroll().catch((err) => setError(err.message)); }, []);

  async function verify(event: React.FormEvent) {
    event.preventDefault();
    try {
      await api.post("/auth/mfa/verify", { code });
      await refresh();
      navigate("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "验证失败");
    }
  }

  return <div className="sb-login-wrap"><div style={{ maxWidth: 520, width: "100%" }} className="sb-card"><h1>绑定并验证 MFA</h1><p className="sb-muted">审核员与管理员首次登录必须绑定动态验证码。</p>{error && <div className="sb-error">{error}</div>}<p>密钥：<code>{secret || "生成中…"}</code></p><p className="sb-muted">将密钥加入任意 TOTP 验证器，然后输入 6 位动态码。恢复码请离线保存。</p>{codes.length > 0 && <p className="sb-muted">恢复码：{codes.join(" / ")}</p>}<form onSubmit={verify}><Field label="动态验证码"><Input value={code} onChange={(event) => setCode(event.target.value)} /></Field><Button type="submit">完成验证</Button></form></div></div>;
}
