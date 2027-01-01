export type Account = {
  id: string;
  username: string;
  display_name: string;
  email?: string | null;
  phone?: string | null;
  roles: string[];
  primary_role: string;
  status: number;
  mfa_enabled?: boolean;
  must_change_password?: boolean;
  last_login_at?: string | null;
  created_at?: string | null;
};

export type SessionResponse = {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  refresh_expires_in: number;
  account: Account;
  permissions: string[];
  restricted: boolean;
};

/** 只存恢复会话所需的令牌与过期时间，不把账号资料/业务数据写到磁盘。 */
export type StoredSession = {
  accessToken: string;
  refreshToken: string;
  accessExpiresAt: number;
  refreshExpiresAt: number;
};

export type TokenStore = {
  get(): Promise<StoredSession | null>;
  set(session: StoredSession): Promise<void>;
  clear(): Promise<void>;
};
