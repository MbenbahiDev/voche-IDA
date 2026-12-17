import { Loader2, MessageSquare } from 'lucide-react';
import { Button, type ButtonProps } from '../ui/button';
import { useOpenChat } from '../../hooks/useMessaging';

interface MessageButtonProps {
  userId: string;
  /** A chat about this Request: one of you posted it and the other answered it. */
  requestId?: string;
  label?: string;
  size?: ButtonProps['size'];
  variant?: ButtonProps['variant'];
  className?: string;
}

/**
 * Opens the chat with someone, creating it the first time. If they don't take messages from you,
 * a message says why (never that they blocked you).
 */
export function MessageButton({ userId, requestId, label = 'Message', size = 'sm', variant = 'outline', className }: MessageButtonProps) {
  const { open, opening } = useOpenChat();
  return (
    <Button size={size} variant={variant} className={`cursor-pointer ${className ?? ''}`} disabled={opening === userId}
            onClick={() => open(userId, requestId)}>
      {opening === userId ? <Loader2 className="animate-spin" /> : <MessageSquare />} {label}
    </Button>
  );
}
