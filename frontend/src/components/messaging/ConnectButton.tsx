import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, Clock, Loader2, UserPlus } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../ui/button';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { MESSAGING_KEY } from '../../hooks/useMessaging';
import { messagingService } from '../../services/messagingService';

/**
 * Connect with someone, or see where the request stands. Shows nothing when you can't connect
 * (the company–patient firewall, blocks): the reason is never spelled out here.
 */
export function ConnectButton({ userId }: { userId: string }) {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const relationship = useQuery({
    queryKey: [...MESSAGING_KEY, 'person', userId],
    queryFn: () => messagingService.relationship(userId),
  });
  const connect = useMutation({
    mutationFn: async () => {
      const rel = relationship.data;
      if (rel?.connection === 'pending_incoming' && rel.connection_id) return messagingService.accept(rel.connection_id);
      return messagingService.connect(userId);
    },
    onSuccess: connection => {
      toast.success(connection.status === 'accepted' ? 'You are now connected' : 'Request sent');
      queryClient.invalidateQueries({ queryKey: MESSAGING_KEY });
    },
    onError: (error) => handleError(error, 'The request could not be sent.'),
  });

  const rel = relationship.data;
  if (!rel) return null;
  if (rel.connection === 'accepted') {
    return <span className="inline-flex items-center gap-1 text-xs text-muted-foreground"><Check size={14} /> Connected</span>;
  }
  if (rel.connection === 'pending_outgoing') {
    return <span className="inline-flex items-center gap-1 text-xs text-muted-foreground"><Clock size={14} /> Request sent</span>;
  }
  if (rel.connection === 'none' && !rel.can_connect) return null;
  return (
    <Button size="sm" variant="ghost" className="cursor-pointer" disabled={connect.isPending} onClick={() => connect.mutate()}>
      {connect.isPending ? <Loader2 className="animate-spin" /> : <UserPlus />}
      {rel.connection === 'pending_incoming' ? 'Accept request' : 'Connect'}
    </Button>
  );
}
