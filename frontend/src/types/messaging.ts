/**
 * Connections and messaging. Mirrors backend/app/schemas/connections.py and messaging.py.
 */
import type { TrustLabel } from './blocks';
import type { RequestStatus } from './requests';

export type MessagePermission = 'everyone' | 'same_community' | 'connections' | 'nobody';

export interface Person {
  id: string;
  display_name: string;
  user_type?: string | null;
  trust_label?: TrustLabel | null;
}

export interface Connection {
  id: string;
  person: Person;
  status: 'pending' | 'accepted' | 'declined';
  /** Who asked: the other person (incoming) or me (outgoing). */
  direction: 'incoming' | 'outgoing';
  created_at: string;
  responded_at?: string | null;
}

export interface ConnectionRequests {
  incoming: Connection[];
  outgoing: Connection[];
}

export interface BlockedPerson {
  person: Person;
  blocked_at: string;
}

/** Where I stand with someone, for the Connect and Message buttons. */
export interface Relationship {
  person: Person;
  connection: 'none' | 'pending_outgoing' | 'pending_incoming' | 'accepted';
  connection_id?: string | null;
  blocked_by_me: boolean;
  can_connect: boolean;
  connect_refusal?: string | null;
  can_message: boolean;
  message_refusal?: string | null;
}

export interface ChatMember {
  person: Person;
  role: 'owner' | 'member';
  joined_at: string;
}

export interface Chat {
  id: string;
  channel_type: 'direct' | 'group_chat' | 'community_chat';
  title?: string | null;
  request?: { id: string; title: string; status: RequestStatus } | null;
  members: ChatMember[];
  member_count: number;
  my_role: 'owner' | 'member';
  unread: number;
  last_message?: { body?: string | null; is_deleted: boolean; is_mine: boolean; created_at: string } | null;
  created_at: string;
  last_message_at?: string | null;
  /** On a single chat only. */
  can_send?: boolean | null;
  send_refusal?: string | null;
}

export interface Message {
  id: string;
  channel_id: string;
  sender?: Person | null;
  /** Empty when the sender deleted it. */
  body?: string | null;
  is_deleted: boolean;
  is_mine: boolean;
  created_at: string;
}

export interface MessagePage {
  data: Message[];
  has_more: boolean;
}

export interface Unread {
  unread: number;
  chats: number;
}

export const MAX_MESSAGE = 4000;

export const MESSAGE_PERMISSIONS: Record<MessagePermission, { label: string; hint: string }> = {
  everyone: { label: 'Everyone', hint: 'Any member can start a chat with you.' },
  same_community: {
    label: 'My connections and communities',
    hint: 'Your connections, and people in your organisations or working groups.',
  },
  connections: { label: 'My connections only', hint: 'Only people you have connected with.' },
  nobody: { label: 'Nobody', hint: 'Nobody can start a new chat with you.' },
};
