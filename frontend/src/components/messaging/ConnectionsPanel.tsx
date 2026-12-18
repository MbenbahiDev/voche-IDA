import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, Loader2, UserMinus, X } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../ui/button';
import { Card } from '../ui/card';
import { Skeleton } from '../ui/skeleton';
import { ReportButton } from '../blocks/ReportButton';
import { TrustBadge } from '../blocks/TrustBadge';
import { MessageButton } from './MessageButton';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { MESSAGING_KEY } from '../../hooks/useMessaging';
import { messagingService } from '../../services/messagingService';
import { MESSAGE_PERMISSIONS, type MessagePermission, type Person } from '../../types/messaging';
import { userTypeLabel } from '../../utils/userTypes';
import { cn } from '../../lib/utils';

function Section({ title, children, note }: { title: string; children: ReactNode; note?: string }) {
  return (
    <Card className="p-5 space-y-3">
      <div>
        <h2 className="font-semibold">{title}</h2>
        {note && <p className="text-sm text-muted-foreground">{note}</p>}
      </div>
      {children}
    </Card>
  );
}

function PersonRow({ person, children }: { person: Person; children?: ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-2 py-2.5">
      <span className="font-medium">{person.display_name}</span>
      {person.user_type && <span className="text-xs text-muted-foreground">{userTypeLabel(person.user_type)}</span>}
      <TrustBadge label={person.trust_label} />
      <span className="ml-auto flex flex-wrap gap-2">{children}</span>
    </li>
  );
}

const Empty = ({ text }: { text: string }) => <p className="text-sm text-muted-foreground">{text}</p>;

/** Connections, requests waiting on either side, who can message me, and the people I blocked. */
export function ConnectionsPanel() {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const [removing, setRemoving] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: MESSAGING_KEY });

  const connections = useQuery({ queryKey: [...MESSAGING_KEY, 'connections'], queryFn: messagingService.connections });
  const requests = useQuery({ queryKey: [...MESSAGING_KEY, 'connection-requests'], queryFn: messagingService.connectionRequests });
  const blocked = useQuery({ queryKey: [...MESSAGING_KEY, 'blocked'], queryFn: messagingService.blocked });
  const settings = useQuery({ queryKey: [...MESSAGING_KEY, 'settings'], queryFn: messagingService.settings });

  const act = useMutation({
    mutationFn: ({ action, id }: { action: 'accept' | 'decline' | 'remove' | 'unblock'; id: string }) => {
      if (action === 'accept') return messagingService.accept(id).then(() => undefined);
      if (action === 'decline') return messagingService.decline(id).then(() => undefined);
      if (action === 'remove') return messagingService.removeConnection(id);
      return messagingService.unblock(id);
    },
    onSuccess: (_, { action }) => {
      toast.success({
        accept: 'You are now connected',
        decline: 'Request declined. They are not told.',
        remove: 'Done',
        unblock: 'Unblocked',
      }[action]);
      setRemoving(null);
      refresh();
    },
    onError: (error) => handleError(error, 'That could not be done.'),
  });

  const save = useMutation({
    mutationFn: (permission: MessagePermission) => messagingService.saveSettings(permission),
    onSuccess: () => { toast.success('Saved'); refresh(); },
    onError: (error) => handleError(error, 'Your choice could not be saved.'),
  });

  const busy = (id: string) => act.isPending && act.variables?.id === id;
  const loading = <div className="space-y-2">{[0, 1].map(i => <Skeleton key={i} className="h-8 w-full" />)}</div>;

  return (
    <div className="grid lg:grid-cols-2 gap-4 items-start">
      <div className="space-y-4">
        <Section title="Requests to connect">
          {requests.isLoading ? loading : !requests.data?.incoming.length ? <Empty text="Nobody is waiting for your answer." /> : (
            <ul className="divide-y divide-border">
              {requests.data.incoming.map(c => (
                <PersonRow key={c.id} person={c.person}>
                  <Button size="sm" className="cursor-pointer" disabled={busy(c.id)} onClick={() => act.mutate({ action: 'accept', id: c.id })}>
                    <Check /> Accept
                  </Button>
                  <Button size="sm" variant="ghost" className="cursor-pointer" disabled={busy(c.id)}
                          onClick={() => act.mutate({ action: 'decline', id: c.id })}>
                    <X /> Decline
                  </Button>
                  <ReportButton type="user" id={c.person.id} iconOnly />
                </PersonRow>
              ))}
            </ul>
          )}
        </Section>

        <Section title="My connections">
          {connections.isLoading ? loading : !connections.data?.length ? (
            <Empty text="No connections yet. Connect with people you meet through Requests and your organisations." />
          ) : (
            <ul className="divide-y divide-border">
              {connections.data.map(c => (
                <PersonRow key={c.id} person={c.person}>
                  <MessageButton userId={c.person.id} />
                  {removing === c.id ? (
                    <>
                      <Button size="sm" variant="destructive" className="cursor-pointer" disabled={busy(c.id)}
                              onClick={() => act.mutate({ action: 'remove', id: c.id })}>
                        Remove
                      </Button>
                      <Button size="sm" variant="ghost" className="cursor-pointer" onClick={() => setRemoving(null)}>Keep</Button>
                    </>
                  ) : (
                    <Button size="sm" variant="ghost" className="cursor-pointer text-muted-foreground"
                            aria-label={`Remove ${c.person.display_name} from my connections`} onClick={() => setRemoving(c.id)}>
                      <UserMinus />
                    </Button>
                  )}
                </PersonRow>
              ))}
            </ul>
          )}
        </Section>

        {!!requests.data?.outgoing.length && (
          <Section title="Waiting for their answer">
            <ul className="divide-y divide-border">
              {requests.data.outgoing.map(c => (
                <PersonRow key={c.id} person={c.person}>
                  <Button size="sm" variant="ghost" className="cursor-pointer" disabled={busy(c.id)}
                          onClick={() => act.mutate({ action: 'remove', id: c.id })}>
                    Take back
                  </Button>
                </PersonRow>
              ))}
            </ul>
          </Section>
        )}
      </div>

      <div className="space-y-4">
        <Section title="Who can start a chat with me"
                 note="People who answered one of your Requests can always write to you about it. Chats already open go on.">
          {settings.isLoading ? loading : (
            <div role="radiogroup" aria-label="Who can start a chat with me" className="space-y-2">
              {(Object.keys(MESSAGE_PERMISSIONS) as MessagePermission[]).map(value => {
                const selected = settings.data?.message_permission === value;
                return (
                  <button
                    key={value}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    disabled={save.isPending}
                    onClick={() => !selected && save.mutate(value)}
                    className={cn(
                      'w-full text-left rounded-lg border p-3 cursor-pointer transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      selected ? 'border-primary-color bg-primary-color/5' : 'border-border hover:bg-muted/50',
                    )}
                  >
                    <span className="flex items-center gap-2 font-medium">
                      {MESSAGE_PERMISSIONS[value].label}
                      {selected && (save.isPending ? <Loader2 size={14} className="animate-spin" /> : <Check size={16} className="text-primary-color" />)}
                    </span>
                    <span className="block text-sm text-muted-foreground">{MESSAGE_PERMISSIONS[value].hint}</span>
                  </button>
                );
              })}
            </div>
          )}
          <p className="text-xs text-muted-foreground">
            Companies can never start a chat with patients or caregivers. They can only write about a Request the VOCHE Team
            approved, to people who answered it.
          </p>
        </Section>

        <Section title="People I blocked" note="They can't connect with you or write to you, and you can't write to them. They aren't told.">
          {blocked.isLoading ? loading : !blocked.data?.length ? <Empty text="You haven't blocked anyone." /> : (
            <ul className="divide-y divide-border">
              {blocked.data.map(b => (
                <PersonRow key={b.person.id} person={b.person}>
                  <Button size="sm" variant="ghost" className="cursor-pointer" disabled={busy(b.person.id)}
                          onClick={() => act.mutate({ action: 'unblock', id: b.person.id })}>
                    Unblock
                  </Button>
                </PersonRow>
              ))}
            </ul>
          )}
        </Section>
      </div>
    </div>
  );
}
