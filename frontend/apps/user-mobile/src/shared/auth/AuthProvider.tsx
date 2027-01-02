import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { ApiError } from "../api/client";
import { apiClient } from "./authClient";
import { unregisterCurrentInstall } from "../push/device";
import { syncPrivacyConsent } from "../privacy/syncPrivacyConsent";
import type { Account } from "./types";

type AuthStatus = "loading" | "authenticated" | "anonymous" | "error";

type AuthContextValue = {
  status: AuthStatus;
  account: Account | null;
  permissions: string[];
  restoreError: string;
  login: (identifier: string, password: string, mfaCode?: string) => Promise<void>;
  logout: () => Promise<void>;
  retryRestore: () => Promise<void>;
  clearLocalSession: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const mountedRef = useRef(true);
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [account, setAccount] = useState<Account | null>(null);
  const [permissions, setPermissions] = useState<string[]>([]);
  const [restoreError, setRestoreError] = useState("");

  const clearAuthState = useCallback(() => {
    queryClient.clear();
    setAccount(null);
    setPermissions([]);
    setStatus("anonymous");
  }, [queryClient]);

  const restore = useCallback(async () => {
    if (!mountedRef.current) return;
    setStatus("loading");
    setRestoreError("");
    try {
      const session = await apiClient.restoreSession();
      if (!mountedRef.current) return;
      if (session) {
        setAccount(session.account);
        setPermissions(session.permissions);
        setStatus("authenticated");
        void syncPrivacyConsent().catch(() => undefined);
      } else {
        clearAuthState();
      }
    } catch (error) {
      if (!mountedRef.current) return;
      setAccount(null);
      setPermissions([]);
      setStatus("error");
      setRestoreError(error instanceof Error ? error.message : "会话恢复失败，请检查网络后重试");
    }
  }, [clearAuthState]);

  useEffect(() => {
    mountedRef.current = true;
    const unsubscribe = apiClient.onSessionExpired(() => {
      if (mountedRef.current) clearAuthState();
    });
    void restore();
    return () => {
      mountedRef.current = false;
      unsubscribe();
    };
  }, [clearAuthState, restore]);

  const login = useCallback(async (identifier: string, password: string, mfaCode?: string) => {
    const session = await apiClient.login(identifier, password, mfaCode);
    if (!mountedRef.current) return;
    setAccount(session.account);
    setPermissions(session.permissions);
    setRestoreError("");
    setStatus("authenticated");
    void syncPrivacyConsent().catch(() => undefined);
  }, []);

  const logout = useCallback(async () => {
    await unregisterCurrentInstall();
    try {
      await apiClient.logout();
    } finally {
      if (mountedRef.current) clearAuthState();
    }
  }, [clearAuthState]);

  const clearLocalSession = useCallback(async () => {
    await apiClient.clearLocalSession();
    if (mountedRef.current) clearAuthState();
  }, [clearAuthState]);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      account,
      permissions,
      restoreError,
      login,
      logout,
      retryRestore: restore,
      clearLocalSession,
    }),
    [account, clearLocalSession, login, logout, permissions, restore, restoreError, status],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function authErrorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "操作失败，请稍后重试";
}
