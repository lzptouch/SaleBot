export type ContentArticle = {
  id: string;
  title: string;
  category: string;
  cover_url?: string;
  summary?: string;
  content: string;
  published_at?: string;
};

export type ArticlePage = {
  items: ContentArticle[];
  total: number;
  page: number;
  page_size: number;
};

export type ContentProduct = {
  id: string;
  title: string;
  image_url?: string;
  price: number;
  status?: string;
};

export type ContentActivityArea = {
  id: string;
  title: string;
  subtitle?: string;
  image_url?: string;
  starts_at?: string;
  ends_at?: string;
  active: boolean;
  products: ContentProduct[];
};

export type ContentPolicy = {
  id: string;
  type: string;
  title: string;
  content: string;
};

export type LiveRoom = {
  id: string;
  title: string;
  cover_url?: string;
  room_id?: string;
  room_url?: string;
  anchor_name?: string;
  starts_at?: string;
  ends_at?: string;
  status: string;
  products: ContentProduct[];
};

export type SelffetchShop = {
  id: string;
  name: string;
  address: string;
  phone: string;
  business_hours: string;
  status: string;
};
