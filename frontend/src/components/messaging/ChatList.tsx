import { Users } from 'lucide-react';
import type { Chat } from '../../types/messaging';
import { formatDistanceToNow } from '../../utils/date';
import { cn } from '../../lib/utils';

/** What a chat is called: the other person for a direct chat, its title for a group. */
export function chatName(chat: Chat, myId?: string): string {
  if (chat.channel_type === 'direct') {
    return chat.members.find(m => m.person.id !== myId)?.person.display_name ?? 'A member';
  }
  return chat.title || chat.request?.title || 'Group chat';
}

function preview(chat: Chat): string {
  const last = chat.last_message;
  if (!last) return 'No messages yet';
  if (last.is_deleted) return 'Message deleted';
  return `${last.is_mine ? 'You: ' : ''}${last.body ?? ''}`;
}

interface ChatListProps {
  chats: Chat[];
  selectedId?: string | null;
  myId?: string;
  onSelect: (id: string) => void;
}

/** My chats, most recent first, with what was said last and how much is unread. */
export function ChatList({ chats, selectedId, myId, onSelect }: ChatListProps) {
  return (
    <ul className="divide-y divide-border" aria-label="Chats">
      {chats.map(chat => {
        const selected = chat.id === selectedId;
        const name = chatName(chat, myId);
        return (
          <li key={chat.id}>
            <button
              type="button"
              onClick={() => onSelect(chat.id)}
              aria-current={selected ? 'true' : undefined}
              className={cn(
                'w-full text-left px-4 py-3 flex gap-3 cursor-pointer transition-colors focus-visible:outline-none focus-visible:bg-muted',
                selected ? 'bg-primary-color/10' : 'hover:bg-muted/60',
              )}
            >
              <span aria-hidden="true"
                    className="h-10 w-10 shrink-0 rounded-full bg-muted flex items-center justify-center text-sm font-semibold">
                {chat.channel_type === 'direct' ? name.slice(0, 2).toUpperCase() : <Users size={18} />}
              </span>
              <span className="flex-1 min-w-0">
                <span className="flex items-baseline gap-2">
                  <span className={cn('truncate', chat.unread ? 'font-bold' : 'font-semibold')}>{name}</span>
                  {chat.last_message_at && (
                    <span className="ml-auto shrink-0 text-xs text-muted-foreground">{formatDistanceToNow(chat.last_message_at)}</span>
                  )}
                </span>
                {chat.request && (
                  <span className="block truncate text-xs text-teal-700 dark:text-teal-300">About: {chat.request.title}</span>
                )}
                <span className="flex items-center gap-2">
                  <span className={cn('truncate text-sm', chat.unread ? 'text-foreground' : 'text-muted-foreground',
                    chat.last_message?.is_deleted && 'italic')}>
                    {preview(chat)}
                  </span>
                  {chat.unread > 0 && (
                    <span className="ml-auto shrink-0 min-w-[20px] h-5 px-1.5 rounded-full bg-primary-color text-white text-xs font-bold flex items-center justify-center"
                          aria-label={`${chat.unread} unread`}>
                      {chat.unread}
                    </span>
                  )}
                </span>
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
