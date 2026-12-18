import { useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { useAuthContext } from '../contexts/AuthContext';
import { messagingService } from '../services/messagingService';
import { useLiveConnected } from './useNotifications';

/** Everything about chats and connections lives under this key: refresh it after any change. */
export const MESSAGING_KEY = ['messaging'];

/** Unread messages for the menu badge. Live events refresh it (and catching up when the live connection comes
 * back); without them it checks every 15 seconds. No slower polling while live: every open page would keep the
 * database awake. */
export function useUnreadMessages() {
  const { isAuthenticated } = useAuthContext();
  const live = useLiveConnected();
  return useQuery({
    queryKey: [...MESSAGING_KEY, 'unread'],
    queryFn: messagingService.unread,
    enabled: isAuthenticated,
    refetchInterval: live ? false : 15_000,
  });
}

/** Opens the chat with someone (about a Request, if given), creating it the first time. */
export function useOpenChat() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isAuthenticated, openAuthModal } = useAuthContext();
  const [opening, setOpening] = useState<string | null>(null);

  const open = useCallback(async (userId: string, requestId?: string) => {
    if (!isAuthenticated) {
      openAuthModal('Sign in to your Voche account to send messages.');
      return;
    }
    setOpening(userId);
    try {
      const chat = await messagingService.openDirect(userId, requestId);
      // A new chat must show up in the list straight away
      await queryClient.invalidateQueries({ queryKey: MESSAGING_KEY });
      navigate(`/messages?chat=${chat.id}`);
    } catch (error) {
      const message = (error as { message?: string })?.message;
      toast.error("You can't message this person", { description: typeof message === 'string' ? message : undefined });
    } finally {
      setOpening(null);
    }
  }, [isAuthenticated, openAuthModal, navigate, queryClient]);

  return { open, opening };
}
