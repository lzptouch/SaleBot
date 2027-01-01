export type TicketItem = {
  id: string;
  title: string;
  content?: string;
  status: string;
  priority: string;
  resolution?: string;
  created_at?: string;
  updated_at?: string;
};

export type TicketCommentItem = {
  id: string;
  author_id?: string;
  author_role?: string;
  content: string;
  created_at?: string;
};

export type TicketDetail = {
  ticket: TicketItem;
  comments: TicketCommentItem[];
};

export type HelpArticleSummary = {
  id: string;
  slug: string;
  title: string;
  category?: string;
  summary?: string;
  view_count?: number;
  helpful_count?: number;
  updated_at?: string;
};

export type HelpArticleDetail = HelpArticleSummary & {
  content: string;
};

export type HelpArticlePage = {
  items: HelpArticleSummary[];
  total: number;
  page: number;
  page_size: number;
};
