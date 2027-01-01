export type MessageCard = Record<string, any>;

export type ChatCitation = string | Record<string, any>;

export type ChatMessage = {
  id?: string;
  msg_id?: string;
  type?: string;
  sender_role?: string;
  sender_id?: string;
  content?: string;
  display_text?: string;
  created_at?: string;
  citations?: ChatCitation[];
  cards?: MessageCard[];
  attachments?: Array<{ url?: string; mime?: string; filename?: string }>;
  ocr_text?: string;
  recalled?: boolean;
};

export type ChatImageAsset = {
  uri: string;
  name: string;
  type: string;
};

export type FeedbackRating = "up" | "down";
