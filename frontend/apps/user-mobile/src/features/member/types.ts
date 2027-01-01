export type MemberLevel = {
  id: string;
  name: string;
  growth_threshold: number;
  discount_rate: number;
  icon?: string;
  benefits?: string[];
  sort_order?: number;
  status?: string;
};

export type MemberProfile = {
  account_id: string;
  growth_value: number;
  total_consume: number;
  level?: MemberLevel | null;
  next_level?: {
    id: string;
    name: string;
    growth_threshold: number;
    gap: number;
  } | null;
  pay_password_set?: boolean;
};

export type MemberPoints = {
  balance: number;
  total_earned: number;
  level: string;
};

export type SignRule = {
  id: string;
  days: number;
  reward_integral: number;
  reward_growth: number;
  is_cycle: boolean;
  status: string;
};

export type SignRecord = {
  id: string;
  sign_date: string;
  days: number;
  reward_integral: number;
  reward_growth: number;
  created_at?: string;
};

export type SignCalendar = {
  month: string;
  today: string;
  signed_today: boolean;
  continuous_days: number;
  total_days: number;
  records: SignRecord[];
  rules: SignRule[];
};

export type SignResult = {
  record: SignRecord;
  already_signed: boolean;
  days: number;
  reward_integral: number;
  reward_growth: number;
};

export type LuckdrawConfig = {
  enabled: boolean;
  cost_integral: number;
  daily_limit: number;
  total_limit: number;
};

export type LuckdrawPrize = {
  id: string;
  name: string;
  prize_type: string;
  value: string;
  weight: number;
  stock: number;
  status: string;
  sort_order: number;
  available: boolean;
};

export type LuckdrawRecord = {
  id: string;
  prize_id: string;
  prize_name: string;
  prize_type: string;
  cost_integral: number;
  result: string;
  prize_points?: number;
  coupon_id?: string;
  points_balance?: number;
  created_at?: string;
};

export type LuckdrawResult = {
  record: LuckdrawRecord;
  idempotent: boolean;
  config: LuckdrawConfig;
};

export type LuckdrawWinner = {
  id: string;
  prize_name: string;
  prize_type: string;
  result: string;
  account_hint: string;
  created_at: string;
};
