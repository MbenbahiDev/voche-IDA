import { Building2, ClipboardCheck, HeartHandshake, Megaphone, Rss, Stethoscope } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { cn } from '../../lib/utils';
import type { TrustLabel } from '../../types/blocks';

/** Colour is only a hint: every badge also has an icon and a text label. Colours are in index.css. */
const TRUST_LABELS: Record<TrustLabel, { label: string; hint: string; icon: LucideIcon; tone: string }> = {
  verified_health_worker: {
    label: 'Verified health worker',
    hint: 'The VOCHE team checked this person\'s professional licence.',
    icon: Stethoscope,
    tone: 'trust-teal',
  },
  verified_organisation: {
    label: 'Verified organisation',
    hint: 'The VOCHE team checked this organisation.',
    icon: Building2,
    tone: 'trust-blue',
  },
  lived_experience: {
    label: 'Lived experience',
    hint: 'Shared by someone from their own experience.',
    icon: HeartHandshake,
    tone: 'trust-coral',
  },
  expert_reviewed: {
    label: 'Expert reviewed',
    hint: 'An expert reviewed this content.',
    icon: ClipboardCheck,
    tone: 'trust-purple',
  },
  sponsored: {
    label: 'Sponsored',
    hint: 'A company paid for or funds this content.',
    icon: Megaphone,
    tone: 'trust-amber',
  },
  automated_feed: {
    label: 'Automated feed',
    hint: 'Imported automatically from another source and not reviewed yet.',
    icon: Rss,
    tone: 'trust-grey',
  },
};

interface TrustBadgeProps {
  /** Nothing is shown without a label. */
  label?: TrustLabel | null;
  className?: string;
}

/**
 * The trust label of a block. Use it on every card, page and search result so they all look the same.
 */
export function TrustBadge({ label, className }: TrustBadgeProps) {
  const info = label ? TRUST_LABELS[label] : undefined;
  if (!info) return null;
  const Icon = info.icon;
  return (
    <span
      title={info.hint}
      className={cn(
        'inline-flex items-center gap-1 rounded-full border border-current/20 px-2 py-0.5 text-xs font-semibold whitespace-nowrap',
        info.tone,
        className,
      )}
    >
      <Icon size={12} strokeWidth={1.75} aria-hidden="true" />
      {info.label}
    </span>
  );
}
