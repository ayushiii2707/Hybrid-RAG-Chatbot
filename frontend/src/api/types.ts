export type Mode = "auto" | "documents" | "general";

export interface User {
  id: string;
  email: string;
  display_name: string;
  role: "user" | "admin";
  email_verified: boolean;
}

export interface Session {
  access_token: string;
  expires_in: number;
  user: User;
}

export interface Source {
  number: number;
  document_id: string;
  title: string;
  page: number | null;
  section: string;
  excerpt: string;
  score: number;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: "complete" | "stopped" | "failed" | "streaming";
  route?: "general" | "documents" | "mixed" | null;
  citations: Source[];
  feedback?: 1 | -1 | null;
}

export interface Conversation {
  id: string;
  title: string;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface Collection {
  id: string;
  name: string;
  is_shared: boolean;
  is_mine: boolean;
}

export interface DocumentInfo {
  id: string;
  collection_id: string;
  filename: string;
  size_bytes: number;
  status: "queued" | "processing" | "ready" | "failed";
  error: string | null;
  page_count: number;
  chunk_count: number;
  created_at: string;
}

export type ChatEvent =
  | { type: "start"; conversation_id: string; user_message_id: string }
  | { type: "status"; stage: string }
  | { type: "sources"; route: string; sources: Source[] }
  | { type: "delta"; text: string }
  | { type: "error"; code: string; message: string }
  | { type: "done"; message: Message };
