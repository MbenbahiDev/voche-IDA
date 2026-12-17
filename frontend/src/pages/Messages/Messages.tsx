import { useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Inbox, LogIn } from 'lucide-react';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/card';
import { Skeleton } from '../../components/ui/skeleton';
import { CompanyGateNotice } from '../../components/blocks/CompanyGateNotice';
import { ChatList } from '../../components/messaging/ChatList';
import { Conversation } from '../../components/messaging/Conversation';
import { ConnectionsPanel } from '../../components/messaging/ConnectionsPanel';
import { useAuthContext } from '../../contexts/AuthContext';
import { MESSAGING_KEY } from '../../hooks/useMessaging';
import { useLiveConnected } from '../../hooks/useNotifications';
import { messagingService } from '../../services/messagingService';
import { cn } from '../../lib/utils';

type Tab = 'chats' | 'connections';

/** /messages: my chats and a conversation side by side, and my connections. */
export default function Messages() {
  const { user, isAuthenticated, openAuthModal } = useAuthContext();
  const [params, setParams] = useSearchParams();
  const live = useLiveConnected();
  const tab: Tab = params.get('tab') === 'connections' ? 'connections' : 'chats';
  const chatId = params.get('chat');

  // Coming from further down another page (a Request's answers, say): start at the top
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  const chats = useQuery({
    queryKey: [...MESSAGING_KEY, 'list'],
    queryFn: messagingService.chats,
    enabled: isAuthenticated,
    refetchInterval: live ? false : 15_000,
  });
  const incoming = useQuery({
    queryKey: [...MESSAGING_KEY, 'connection-requests'],
    queryFn: messagingService.connectionRequests,
    enabled: isAuthenticated,
  });

  if (!isAuthenticated) {
    return (
      <Card className="p-10 text-center space-y-3 max-w-xl mx-auto">
        <p className="font-semibold">Sign in to see your messages</p>
        <Button className="cursor-pointer" onClick={() => openAuthModal('Sign in to your Voche account to see your messages.')}>
          <LogIn /> Sign in
        </Button>
      </Card>
    );
  }

  const select = (id: string | null) => setParams(id ? { chat: id } : {}, { replace: !id });
  const waiting = incoming.data?.incoming.length ?? 0;

  return (
    <div className="space-y-4 pb-12">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold">Messages</h1>
          <p className="text-muted-foreground">Chats with your connections, your communities, and people from your Requests.</p>
        </div>
      </div>
      <CompanyGateNotice />

      <div role="tablist" aria-label="Messages" className="flex gap-2 border-b border-border">
        {([['chats', 'Chats'], ['connections', 'Connections']] as const).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            aria-selected={tab === id}
            onClick={() => setParams(id === 'chats' ? {} : { tab: id }, { replace: true })}
            className={cn(
              'px-4 py-2 -mb-px border-b-2 text-sm font-semibold cursor-pointer transition-colors flex items-center gap-2',
              tab === id ? 'border-primary-color text-primary-color' : 'border-transparent text-muted-foreground hover:text-foreground',
            )}
          >
            {label}
            {id === 'connections' && waiting > 0 && (
              <span className="min-w-[20px] h-5 px-1.5 rounded-full bg-primary-color text-white text-xs font-bold flex items-center justify-center"
                    aria-label={`${waiting} waiting`}>
                {waiting}
              </span>
            )}
          </button>
        ))}
      </div>

      {tab === 'connections' ? <ConnectionsPanel /> : (
        <Card className="overflow-hidden p-0 grid lg:grid-cols-[340px_1fr] h-[calc(100vh-15rem)] min-h-[480px]">
          <div className={cn('border-r border-border overflow-y-auto', chatId && 'hidden lg:block')}>
            {chats.isLoading ? (
              <div className="p-4 space-y-3">{[0, 1, 2].map(i => <Skeleton key={i} className="h-14 w-full" />)}</div>
            ) : !chats.data?.length ? (
              <div className="p-8 text-center space-y-2 text-sm text-muted-foreground">
                <Inbox className="mx-auto" aria-hidden="true" />
                <p className="font-semibold text-foreground">No chats yet</p>
                <p>Message the people you meet through Requests, your organisations and your connections.</p>
              </div>
            ) : (
              <ChatList chats={chats.data} selectedId={chatId} myId={user?.id} onSelect={select} />
            )}
          </div>
          <div className={cn('min-h-0', !chatId && 'hidden lg:flex lg:items-center lg:justify-center')}>
            {chatId ? (
              <Conversation key={chatId} chatId={chatId} myId={user?.id} onBack={() => select(null)} />
            ) : (
              <p className="text-sm text-muted-foreground">Choose a chat to read it.</p>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
