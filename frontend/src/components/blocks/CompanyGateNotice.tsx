import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Lock } from 'lucide-react';
import { useAuthContext } from '../../contexts/AuthContext';
import { verificationService } from '../../services/verificationService';

const STEPS: Record<string, string> = {
  account: 'the VOCHE team verifies your company account',
  company: 'your company is verified (one of its admins sends its registration)',
  membership: 'you are verified for that organisation',
};

/**
 * For industry users who can't post or answer Requests or send messages yet: says what is missing.
 * Shows nothing for everyone else. Put it above anything the company gate protects.
 */
export function CompanyGateNotice({ showLink = true }: { showLink?: boolean }) {
  const { user, isAuthenticated } = useAuthContext();
  const isIndustry = user?.user_type === 'industry';
  const mine = useQuery({
    queryKey: ['verifications', 'mine'],
    queryFn: verificationService.getMine,
    enabled: isAuthenticated && isIndustry,
  });
  const gate = mine.data?.company_gate;
  if (!isIndustry || !gate || gate.allowed) return null;

  return (
    <div role="status" className="rounded-xl border border-amber-500/40 bg-amber-500/5 p-4 text-sm flex gap-3">
      <Lock size={18} className="shrink-0 mt-0.5 text-amber-600" aria-hidden="true" />
      <div className="space-y-1">
        <p className="font-semibold">You can't post or answer Requests or send messages yet</p>
        <p className="text-muted-foreground">
          Industry accounts can do this once {gate.missing.map(m => STEPS[m]).join(', and ')}.
          Patients and caregivers can only be reached through Requests the VOCHE team has approved.
        </p>
        {showLink && (
          <Link to="/patientdashboard?tab=verification" className="inline-block font-medium text-primary-color hover:underline">
            Go to verification
          </Link>
        )}
      </div>
    </div>
  );
}
