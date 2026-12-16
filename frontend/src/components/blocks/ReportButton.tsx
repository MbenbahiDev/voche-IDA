import { useState } from 'react';
import { Flag } from 'lucide-react';
import { Button } from '../ui/button';
import { ReportModal } from '../community/ReportModal';
import { useAuthContext } from '../../contexts/AuthContext';
import { REPORT_TARGET_NAMES, type ReportTargetType } from '../../types/blocks';

interface ReportButtonProps {
  type: ReportTargetType;
  id: string;
  /** Only the flag, for small cards and lists. */
  iconOnly?: boolean;
  className?: string;
}

/**
 * Report any block: <ReportButton type="trial" id={trial.trial_id} />.
 * Asks visitors to sign in first. Don't show it on the user's own content.
 */
export function ReportButton({ type, id, iconOnly = false, className }: ReportButtonProps) {
  const { isAuthenticated, openAuthModal } = useAuthContext();
  const [open, setOpen] = useState(false);
  const [reportedId, setReportedId] = useState<string | null>(null);
  const reported = reportedId === id;
  const label = reported ? 'Reported' : `Report this ${REPORT_TARGET_NAMES[type]}`;

  const handleClick = () => {
    if (!isAuthenticated) {
      openAuthModal('Sign in to your Voche account to report inappropriate content.');
      return;
    }
    setOpen(true);
  };

  return (
    <>
      <Button
        type="button"
        variant="ghost"
        size={iconOnly ? 'icon' : 'sm'}
        onClick={handleClick}
        disabled={reported}
        aria-label={label}
        title={label}
        className={`gap-1.5 text-muted-foreground hover:text-destructive cursor-pointer ${className ?? ''}`}
      >
        <Flag size={14} strokeWidth={1.75} aria-hidden="true" />
        {!iconOnly && (reported ? 'Reported' : 'Report')}
      </Button>
      <ReportModal
        target={open ? { type, id } : null}
        onClose={() => setOpen(false)}
        onReported={(target) => setReportedId(target.id)}
      />
    </>
  );
}
