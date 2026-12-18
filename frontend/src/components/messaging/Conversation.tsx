import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Ban, Loader2, Lock, LogOut, Send, Trash2, UserMinus, Users } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../ui/button';
import { Skeleton } from '../ui/skeleton';
import { Textarea } from '../ui/textarea';
import { TrustBadge } from '../blocks/TrustBadge';
import { ReportButton } from '../blocks/ReportButton';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { MESSAGING_KEY } from '../../hooks/useMessaging';
import { useLiveConnected } from '../../hooks/useNotifications';
import { messagingService } from '../../services/messagingService';
import { MAX_MESSAGE, type Message } from '../../types/messaging';
import { formatTime } from '../../utils/date';
import { cn } from '../../lib/utils';
import { chatName } from './ChatList';
import { ConnectButton } from './ConnectButton';

function dayLabel(date: Date): string {
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return 'Today';
  if (date.toDateString() === yesterday.toDateString()) return 'Yesterday';
  return date.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' });
}

/** One message. The sender can delete their own after confirming; nobody can edit. */
function Bubble({ message, showSender, onDelete, deleting }: {
  message: Message; showSender: boolean; onDelete: () => void; deleting: boolean;
}) {
  const [confirming, setConfirming] = useState(false);
  const mine = message.is_mine;
  return (
    <div className={cn('group flex flex-col max-w-[80%]', mine ? 'ml-auto items-end' : 'items-start')}>
      {showSender && !mine && (
        <span className="text-xs text-muted-foreground mb-0.5 px-1">{message.sender?.display_name ?? 'A member'}</span>
      )}
      <div className="flex items-center gap-1.5">
        {mine && !message.is_deleted && (
          confirming ? (
            <span className="flex items-center gap-1 text-xs">
              <span>Delete?</span>
              <button type="button" className="font-semibold text-destructive cursor-pointer hover:underline" disabled={deleting}
                      onClick={() => { onDelete(); setConfirming(false); }}>Yes</button>
              <button type="button" className="cursor-pointer hover:underline" onClick={() => setConfirming(false)}>No</button>
            </span>
          ) : (
            <button type="button" aria-label="Delete this message" onClick={() => setConfirming(true)}
                    className="p-1 rounded text-muted-foreground opacity-0 group-hover:opacity-100 focus-visible:opacity-100 hover:text-destructive cursor-pointer">
              <Trash2 size={14} />
            </button>
          )
        )}
        <div className={cn(
          'rounded-2xl px-3.5 py-2 text-sm whitespace-pre-wrap break-words',
          message.is_deleted ? 'italic text-muted-foreground border border-dashed border-border'
            : mine ? 'bg-primary-color text-white rounded-br-md' : 'bg-muted rounded-bl-md',
        )}>
          {message.is_deleted ? 'Message deleted' : message.body}
        </div>
        {!mine && !message.is_deleted && (
          <span className="opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
            <ReportButton type="message" id={message.id} iconOnly />
          </span>
        )}
      </div>
      <span className="text-[11px] text-muted-foreground mt-0.5 px-1">{formatTime(message.created_at)}</span>
    </div>
  );
}

interface ConversationProps {
  chatId: string;
  myId?: string;
  /** On small screens: back to the list. */
  onBack: () => void;
}

/** A chat: its messages, the box to write in, and what you can do in it. */
export function Conversation({ chatId, myId, onBack }: ConversationProps) {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const live = useLiveConnected();
  const [draft, setDraft] = useState('');
  const [older, setOlder] = useState<Message[]>([]);
  const [hasOlder, setHasOlder] = useState<boolean | null>(null);
  const [showMembers, setShowMembers] = useState(false);
  const [confirm, setConfirm] = useState<'block' | 'leave' | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: MESSAGING_KEY });

  const chat = useQuery({ queryKey: [...MESSAGING_KEY, 'chat', chatId], queryFn: () => messagingService.chat(chatId), retry: false });
  const latest = useQuery({
    queryKey: [...MESSAGING_KEY, 'messages', chatId],
    queryFn: () => messagingService.messages(chatId),
    refetchInterval: live ? false : 10_000,
  });

  useEffect(() => {
    setOlder([]);
    setHasOlder(null);
    setDraft('');
    setShowMembers(false);
    setConfirm(null);
  }, [chatId]);

  const messages = useMemo(() => {
    const seen = new Set<string>();
    return [...older, ...(latest.data?.data ?? [])].filter(m => !seen.has(m.id) && seen.add(m.id));
  }, [older, latest.data]);
  const moreBefore = hasOlder ?? latest.data?.has_more ?? false;

  // Read as soon as it's on screen, and keep the latest message in view
  const lastId = latest.data?.data.at(-1)?.id;
  useEffect(() => {
    if (!lastId) return;
    endRef.current?.scrollIntoView({ block: 'end' });
    messagingService.markRead(chatId).then(unread => {
      queryClient.setQueryData([...MESSAGING_KEY, 'unread'], unread);
      queryClient.invalidateQueries({ queryKey: [...MESSAGING_KEY, 'list'] });
    }).catch(() => undefined);
  }, [lastId, chatId, queryClient]);

  const loadOlder = useMutation({
    mutationFn: () => messagingService.messages(chatId, messages[0]?.id),
    onSuccess: page => {
      setOlder(current => [...page.data, ...current]);
      setHasOlder(page.has_more);
    },
    onError: (error) => handleError(error, 'Earlier messages could not be loaded.'),
  });

  const send = useMutation({
    mutationFn: (body: string) => messagingService.send(chatId, body),
    onSuccess: () => {
      setDraft('');
      queryClient.invalidateQueries({ queryKey: [...MESSAGING_KEY, 'messages', chatId] });
      queryClient.invalidateQueries({ queryKey: [...MESSAGING_KEY, 'list'] });
    },
    onError: (error) => {
      handleError(error, 'Your message could not be sent.');
      queryClient.invalidateQueries({ queryKey: [...MESSAGING_KEY, 'chat', chatId] });
    },
  });

  const remove = useMutation({
    mutationFn: (messageId: string) => messagingService.deleteMessage(chatId, messageId),
    onSuccess: updated => {
      setOlder(current => current.map(m => (m.id === updated.id ? updated : m)));
      queryClient.invalidateQueries({ queryKey: [...MESSAGING_KEY, 'messages', chatId] });
      queryClient.invalidateQueries({ queryKey: [...MESSAGING_KEY, 'list'] });
    },
    onError: (error) => handleError(error, 'The message could not be deleted.'),
  });

  const other = chat.data?.channel_type === 'direct' ? chat.data.members.find(m => m.person.id !== myId)?.person : undefined;

  const block = useMutation({
    mutationFn: () => messagingService.block(other!.id),
    onSuccess: () => { toast.success(`You blocked ${other?.display_name}. They aren't told.`); setConfirm(null); refresh(); },
    onError: (error) => handleError(error, 'Could not block this person.'),
  });

  const leave = useMutation({
    mutationFn: (userId: string) => messagingService.removeMember(chatId, userId),
    onSuccess: (_, userId) => {
      if (userId === myId) {
        toast.success('You left the group chat');
        onBack();
      } else {
        toast.success('Taken out of the group chat');
      }
      setConfirm(null);
      refresh();
    },
    onError: (error) => handleError(error, 'That could not be done.'),
  });

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const body = draft.trim();
    if (body && !send.isPending) send.mutate(body);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };

  if (chat.isLoading) {
    return <div className="p-4 space-y-3">{[0, 1, 2].map(i => <Skeleton key={i} className="h-10 w-2/3 rounded-2xl" />)}</div>;
  }
  if (chat.isError || !chat.data) {
    return (
      <div className="p-8 text-center text-sm text-muted-foreground space-y-2">
        <p>This chat isn't available.</p>
        <Button variant="outline" size="sm" className="cursor-pointer" onClick={onBack}><ArrowLeft /> Back to chats</Button>
      </div>
    );
  }

  const data = chat.data;
  const group = data.channel_type === 'group_chat';
  let lastDay = '';

  return (
    <div className="flex flex-col h-full min-h-0">
      {/* Header */}
      <div className="flex items-center gap-3 px-4 py-3 border-b border-border">
        <button type="button" onClick={onBack} className="lg:hidden p-1 rounded hover:bg-muted cursor-pointer" aria-label="Back to chats">
          <ArrowLeft size={18} />
        </button>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <h2 className="font-semibold truncate">{chatName(data, myId)}</h2>
            {other && <TrustBadge label={other.trust_label} />}
          </div>
          {data.request && (
            <Link to={`/requests/${data.request.id}`} className="block truncate text-xs text-teal-700 dark:text-teal-300 hover:underline">
              About: {data.request.title}
            </Link>
          )}
        </div>
        {group && (
          <Button size="sm" variant="ghost" className="cursor-pointer" aria-expanded={showMembers} onClick={() => setShowMembers(v => !v)}>
            <Users /> {data.member_count}
          </Button>
        )}
        {other && <ConnectButton userId={other.id} />}
        {other && (
          <Button size="sm" variant="ghost" className="cursor-pointer text-muted-foreground" onClick={() => setConfirm('block')}>
            <Ban /> Block
          </Button>
        )}
        {other && <ReportButton type="user" id={other.id} iconOnly />}
        {group && data.my_role !== 'owner' && (
          <Button size="sm" variant="ghost" className="cursor-pointer text-muted-foreground" onClick={() => setConfirm('leave')}>
            <LogOut /> Leave
          </Button>
        )}
      </div>

      {confirm && (
        <div role="alertdialog" aria-label="Confirm" className="mx-4 mt-3 rounded-lg border border-border p-3 text-sm space-y-2">
          <p>
            {confirm === 'block'
              ? `Block ${other?.display_name}? Neither of you can write to the other, and any connection ends. They aren't told.`
              : 'Leave this group chat? You can only come back if its owner adds you again.'}
          </p>
          <div className="flex gap-2">
            <Button size="sm" variant="destructive" className="cursor-pointer" disabled={block.isPending || leave.isPending}
                    onClick={() => (confirm === 'block' ? block.mutate() : leave.mutate(myId!))}>
              {confirm === 'block' ? 'Block' : 'Leave'}
            </Button>
            <Button size="sm" variant="ghost" className="cursor-pointer" onClick={() => setConfirm(null)}>Cancel</Button>
          </div>
        </div>
      )}

      {showMembers && group && (
        <ul className="mx-4 mt-3 rounded-lg border border-border divide-y divide-border text-sm" aria-label="Members">
          {data.members.map(member => (
            <li key={member.person.id} className="flex items-center gap-2 px-3 py-2">
              <span className="font-medium">{member.person.display_name}</span>
              <TrustBadge label={member.person.trust_label} />
              {member.role === 'owner' && <span className="text-xs text-muted-foreground">Runs this chat</span>}
              <span className="ml-auto flex items-center gap-1">
                {data.my_role === 'owner' && member.role !== 'owner' && (
                  <Button size="sm" variant="ghost" className="cursor-pointer text-muted-foreground"
                          disabled={leave.isPending} onClick={() => leave.mutate(member.person.id)}>
                    <UserMinus /> Take out
                  </Button>
                )}
                {member.person.id !== myId && <ReportButton type="user" id={member.person.id} iconOnly />}
              </span>
            </li>
          ))}
        </ul>
      )}

      {/* Messages */}
      <div className="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-3" role="log" aria-live="polite" aria-label="Messages">
        {moreBefore && (
          <div className="text-center">
            <Button size="sm" variant="ghost" className="cursor-pointer" disabled={loadOlder.isPending} onClick={() => loadOlder.mutate()}>
              {loadOlder.isPending && <Loader2 className="animate-spin" />} Load earlier messages
            </Button>
          </div>
        )}
        {latest.isLoading ? (
          <Skeleton className="h-10 w-1/2 rounded-2xl" />
        ) : messages.length === 0 ? (
          <p className="text-center text-sm text-muted-foreground py-8">No messages yet. Say hello.</p>
        ) : messages.map((message, index) => {
          const day = dayLabel(new Date(message.created_at));
          const showDay = day !== lastDay;
          lastDay = day;
          const previous = messages[index - 1];
          const showSender = group && (!previous || previous.sender?.id !== message.sender?.id || showDay);
          return (
            <div key={message.id}>
              {showDay && <p className="text-center text-xs text-muted-foreground my-2">{day}</p>}
              <Bubble message={message} showSender={showSender} deleting={remove.isPending}
                      onDelete={() => remove.mutate(message.id)} />
            </div>
          );
        })}
        <div ref={endRef} />
      </div>

      {/* Writing */}
      {data.can_send === false ? (
        <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground flex gap-2">
          <Lock size={16} className="shrink-0 mt-0.5" aria-hidden="true" /> {data.send_refusal ?? "You can't write in this chat."}
        </p>
      ) : (
        <form onSubmit={submit} className="border-t border-border p-3 flex items-end gap-2">
          <div className="flex-1">
            <Textarea
              rows={2}
              maxLength={MAX_MESSAGE}
              value={draft}
              onChange={e => setDraft(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Write a message. Enter sends, Shift+Enter starts a new line."
              aria-label="Message"
              className="resize-none"
            />
            {draft.length > MAX_MESSAGE - 200 && (
              <p className="text-xs text-muted-foreground mt-1">{draft.length} of {MAX_MESSAGE} characters</p>
            )}
          </div>
          <Button type="submit" className="cursor-pointer" disabled={!draft.trim() || send.isPending} aria-label="Send">
            {send.isPending ? <Loader2 className="animate-spin" /> : <Send />}
          </Button>
        </form>
      )}
    </div>
  );
}
