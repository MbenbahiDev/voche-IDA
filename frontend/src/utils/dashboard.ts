/**
 * The dashboard that holds a user's profile and settings.
 */
export function dashboardPathFor(userType?: string | null): string {
  return userType === 'healthcare_professional' ? '/hcpdashboard' : '/patientdashboard';
}

const ROLE_LABELS: Record<string, string> = {
  patient: 'Patient Advocate',
  caregiver: 'Caregiver',
  healthcare_professional: 'Healthcare Professional',
  researcher: 'Researcher',
  student: 'Student',
  civil_society: 'Civil Society',
  policymaker: 'Policymaker',
  industry: 'Industry',
  other: 'Member',
};

/**
 * The role shown on the dashboard header.
 */
export function roleLabelFor(userType?: string | null, platformRole?: string | null): string {
  if (platformRole === 'admin') return 'Administrator';
  if (platformRole === 'security') return 'VOCHE Team / Security';
  return (userType && ROLE_LABELS[userType]) || 'Member';
}
