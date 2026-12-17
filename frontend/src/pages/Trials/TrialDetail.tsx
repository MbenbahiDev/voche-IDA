import { useState } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { Card } from "../../components/ui/card";
import { Skeleton } from "../../components/ui/skeleton";
import { Button } from "../../components/ui/button";
import { Badge } from "../../components/ui/badge";
import {
  ArrowLeft,
  Heart,
  MapPin,
  Calendar,
  Building,
  Clock,
  CheckCircle2,
  HelpCircle,
  ChevronRight,
  ShieldCheck,
  Activity,
  FlaskConical,
} from "lucide-react";
import { trialService } from "../../services/trialService";
import { useTrialById } from "../../hooks/useTrialById";
import { useTrials } from "../../hooks/useTrials";
import { EligibilityScreenerModal } from "../../components/trials/EligibilityScreenerModal";
import { ReferPatientModal } from "../../components/trials/ReferPatientModal";
import { DigitalConsentModal } from "../../components/trials/DigitalConsentModal";

import { useSaveTrial } from "../../hooks/useSaveTrial";
import { toast } from "sonner";
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuthContext } from "../../contexts/AuthContext";

export default function TrialDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { isAuthenticated, openAuthModal, user } = useAuthContext();
  const isVerifiedHcp = user?.user_type === "healthcare_professional" && user.is_verified;

  const { data: trial, isLoading, error } = useTrialById(id);
  const { data: allTrials = [] } = useTrials();

  const { toggleSave, isSaved: getIsSaved } = useSaveTrial();
  const isSaved = getIsSaved(id ?? "");

  const [isConnected, setIsConnected] = useState(false);
  const [isConnecting, setIsConnecting] = useState(false);
  const [consentReferralId, setConsentReferralId] = useState<string | null>(null);

  const handleEnroll = () => {
    if (!isAuthenticated) {
      openAuthModal("Sign in to your Voche account to enroll in clinical trials.");
      return;
    }
    if (!id) return;
    trialService
      .selfEnroll(id)
      .then((referral) => setConsentReferralId(referral.id))
      .catch((err) => toast.error("Could not start enrollment", { description: err.message }));
  };

  const handleConnect = () => {
    if (!isAuthenticated) {
      openAuthModal("Sign in to your Voche account to connect with clinical trials.");
      return;
    }
    if (id) {
      if (isConnected) {
        toast.info("Request Already Pending", {
          description: "You have already requested to connect with this trial.",
        });
        return;
      }
      setIsConnecting(true);
      trialService
        .expressInterest(id)
        .then(() => {
          setIsConnected(true);
          toast.success("Connection Request Sent", {
            description:
              "A trial coordinator will review your profile and contact you shortly.",
          });
        })
        .catch((err) => toast.error("Could not send request", { description: err.message }))
        .finally(() => setIsConnecting(false));
    }
  };

  const rules = trial?.eligibility_rules ?? {};
  const hasRules = Object.values(rules).some((v) => (Array.isArray(v) ? v.length > 0 : v != null && v !== "all"));

  if (isLoading) {
    return (
      <div className="container mx-auto p-4 md:p-8 space-y-6">
        <Skeleton className="h-9 w-32" />
        <Skeleton className="h-40" />
        <div className="grid lg:grid-cols-3 gap-8">
          <div className="lg:col-span-2 space-y-6">
            <Skeleton className="h-64" />
            <Skeleton className="h-48" />
            <Skeleton className="h-56" />
          </div>
          <div className="space-y-6">
            <Skeleton className="h-48" />
            <Skeleton className="h-40" />
          </div>
        </div>
      </div>
    );
  }

  if (error || !trial) {
    return (
      <div className="container mx-auto p-4 md:p-8">
        <Button
          variant="ghost"
          onClick={() => navigate("/trials")}
          className="gap-2 pl-0 hover:bg-transparent hover:text-primary-color transition-colors mb-6 cursor-pointer"
        >
          <ArrowLeft size={16} />
          Back to Trials
        </Button>
        <Card className="p-16 text-center border-dashed">
          <Activity className="mx-auto mb-4 text-muted-foreground opacity-50" size={64} />
          <h2 className="text-xl font-semibold mb-2">Trial not found</h2>
          <p className="text-muted-foreground mb-6">
            The trial you're looking for doesn't exist or may have been removed.
          </p>
          <Button className="cursor-pointer" onClick={() => navigate("/trials")}>Browse All Trials</Button>
        </Card>
      </div>
    );
  }

  const relatedTrials = allTrials
    .filter(
      (t) =>
        t.trial_id !== trial.trial_id &&
        t.disease_area === trial.disease_area
    )
    .slice(0, 2);

  return (
    <div className="container mx-auto p-4 md:p-8 space-y-6 animate-in fade-in duration-500">
      <div>
        <Button
          variant="ghost"
          onClick={() => navigate("/trials")}
          className="gap-2 pl-0 hover:bg-transparent hover:text-primary-color transition-colors cursor-pointer"
        >
          <ArrowLeft size={16} />
          Back to Trials
        </Button>
      </div>

      <PageHeader
        title={trial.title}
        description={trial.summary || ""} 
        variant="green"
        badgeText={`${trial.disease_area} • ${trial.phase}`} 
        className="mb-8"
        action={
          <div className="flex flex-col sm:flex-row gap-3 min-w-[200px] justify-center sm:justify-end">
            {isVerifiedHcp && ["Recruiting", "Not yet recruiting"].includes(trial.status) && (
              <ReferPatientModal trialId={trial.trial_id ?? id!}>
                <Button className="font-bold shadow-lg h-12 px-6 rounded-xl transition-all hover:scale-105 bg-white text-primary-color hover:bg-white/90 cursor-pointer">
                  Refer a Patient
                </Button>
              </ReferPatientModal>
            )}
            <Button
              className={`font-bold shadow-lg h-12 px-6 rounded-xl transition-all hover:scale-105 ${
                isConnected
                  ? "text-success-color hover:text-success-color/90 text-success-foreground cursor-default"
                  : "bg-white text-primary-color hover:bg-white/90 cursor-pointer"
              }`}
              onClick={handleConnect}
              disabled={isConnected || isConnecting}
            >
              {isConnected ? (
                <><CheckCircle2 size={18} className="mr-2" /> Request Pending</>
              ) : (
                "Connect with Trial"
              )}
            </Button>
            <Button
              variant="outline"
              className={`h-12 px-4 rounded-xl border transition-colors cursor-pointer ${
                isSaved
                  ? "bg-white/20 border-white/40 text-white hover:bg-white/30"
                  : "bg-transparent border-white/30 text-white hover:bg-white/10"
              }`}
              onClick={() => {
                if (!isAuthenticated) {
                  openAuthModal("Sign in to your Voche account to save clinical trials.");
                  return;
                }
                toggleSave(id!);
              }}
            >
              <Heart
                size={20}
                className={`mr-2 transition-transform duration-300 ${isSaved ? "fill-red-500 text-red-500 scale-110" : ""}`}
              />
              {isSaved ? "Saved" : "Save"}
            </Button>
          </div>
        }
      />

      <div className="grid lg:grid-cols-3 gap-8">
        <div className="lg:col-span-2 space-y-8">
          {/* Overview */}
          <Card className="p-6 md:p-8 border-border/60 shadow-sm">
            <h2 className="text-xl font-bold mb-6 flex items-center gap-2">
              <Activity size={20} className="text-primary-color" />
              Overview
            </h2>
            <div className="grid sm:grid-cols-2 gap-6">
              <div className="flex items-start gap-4 p-4 bg-muted/30 rounded-xl border border-transparent hover:border-primary/20 transition-colors">
                <Building className="text-primary-color mt-1" size={20} />
                <div>
                  <div className="text-xs font-bold text-muted-foreground uppercase tracking-wider mb-1">Sponsor</div>
                  <div className="font-medium">{trial.sponsor || "N/A"}</div>
                </div>
              </div>
              <div className="flex items-start gap-4 p-4 bg-muted/30 rounded-xl border border-transparent hover:border-primary/20 transition-colors">
                <MapPin className="text-primary-color mt-1" size={20} />
                <div>
                  <div className="text-xs font-bold text-muted-foreground uppercase tracking-wider mb-1">Location</div>
                  <div className="font-medium">{trial.countries?.[0] || "Not specified"}</div>
                </div>
              </div>
              <div className="flex items-start gap-4 p-4 bg-muted/30 rounded-xl border border-transparent hover:border-primary/20 transition-colors">
                <Calendar className="text-primary-color mt-1" size={20} />
                <div>
                  <div className="text-xs font-bold text-muted-foreground uppercase tracking-wider mb-1">Start Date</div>
                  <div className="font-medium">
                    {trial.start_date
                      ? new Date(trial.start_date).toLocaleDateString()
                      : "TBD"}
                  </div>
                </div>
              </div>
              <div className="flex items-start gap-4 p-4 bg-muted/30 rounded-xl border border-transparent hover:border-primary/20 transition-colors">
                <Clock className="text-primary-color mt-1" size={20} />
                <div>
                  <div className="text-xs font-bold text-muted-foreground uppercase tracking-wider mb-1">Est. Completion</div>
                  <div className="font-medium">
                    {trial.estimated_completion
                      ? new Date(trial.estimated_completion).toLocaleDateString()
                      : "TBD"}
                  </div>
                </div>
              </div>
            </div>

            {/* Enrollment Progress */}
            {(() => {
              const currentEnrollment = trial.enrollment_count ?? trial.enrollment ?? 0;
              return (
                <div className="mt-8 pt-6 border-t border-dashed">
                  <div className="flex justify-between text-sm mb-2 font-medium">
                    <span className="text-muted-foreground">Enrollment Progress</span>
                    <span className="text-primary-color font-bold">
                      {currentEnrollment} / {trial.max_enrollment || "?"} Participants
                    </span>
                  </div>
                  <div className="h-3 bg-muted rounded-full overflow-hidden">
                    <div
                      className="h-full bg-primary-color rounded-full transition-all duration-1000 ease-out"
                      style={{
                        width: trial.max_enrollment
                          ? `${Math.min((currentEnrollment / trial.max_enrollment) * 100, 100)}%`
                          : "0%",
                      }}
                    />
                  </div>
                </div>
              );
            })()}
          </Card>

          {/* Eligibility Criteria */}
          {trial.eligibility_criteria && (
            <Card className="p-6 md:p-8 border-border/60 shadow-sm">
              <h2 className="text-xl font-bold mb-6 flex items-center gap-2">
                <ShieldCheck size={20} className="text-primary-color" />
                Eligibility Criteria
              </h2>
              <div className="p-4 bg-muted/20 rounded-xl border border-muted">
                <p className="text-foreground/90 leading-relaxed whitespace-pre-line">
                  {trial.eligibility_criteria}
                </p>
              </div>
            </Card>
          )}

          {/* Eligibility Check */}
          <Card className="p-6 md:p-8 border-l-4 border-l-primary shadow-lg overflow-hidden relative">
            <div className="absolute top-0 right-0 p-8 opacity-5 pointer-events-none">
              <FlaskConical size={140} />
            </div>
            <h2 className="text-xl font-bold mb-6">Eligibility Check</h2>
            {hasRules ? (
              <div className="text-center py-8">
                <div className="w-16 h-16 bg-primary-color/10 rounded-full flex items-center justify-center mx-auto mb-6 ring-4 ring-primary/5">
                  <HelpCircle className="text-primary-color" size={32} />
                </div>
                <p className="text-muted-foreground mb-8 max-w-md mx-auto">
                  Answer a few questions to see if you might be a good fit for this clinical trial.
                </p>
                <EligibilityScreenerModal trialId={trial.trial_id ?? id!} rules={rules} onConnect={handleConnect}
                  onEnroll={trial.status === "Recruiting" && (!user || user.user_type === "patient") ? handleEnroll : undefined}>
                  <Button
                    style={{ backgroundColor: "hsl(var(--primary))", color: "white" }}
                    size="lg"
                    className="shadow-md rounded-xl px-8 cursor-pointer"
                  >
                    Check Eligibility
                  </Button>
                </EligibilityScreenerModal>
                {consentReferralId && (
                  <DigitalConsentModal referralId={consentReferralId} open onOpenChange={(o) => !o && setConsentReferralId(null)} />
                )}
              </div>
            ) : (
              <div className="text-center py-8 text-muted-foreground">
                <HelpCircle className="mx-auto mb-3 opacity-40" size={32} />
                <p className="text-sm">No automated eligibility check for this trial yet. Read the criteria above or contact the trial team.</p>
              </div>
            )}
          </Card>

          {/* Trial Locations */}
          <Card className="p-6 md:p-8 border-border/60 shadow-sm">
            <h2 className="text-xl font-bold mb-6 flex items-center gap-2">
              <MapPin size={20} className="text-primary-color" />
              Trial Locations
            </h2>
            <div className="space-y-3">
              {(trial.countries?.length ? trial.countries : ["Not specified"]).map((country, idx) => (
                <div key={idx} className="flex items-center justify-between p-5 bg-muted/20 rounded-xl border hover:border-primary/30 transition-colors">
                  <div className="flex items-center gap-4">
                    <div className="bg-primary-color/10 p-2.5 rounded-full">
                      <MapPin className="text-primary-color" size={20} />
                    </div>
                    <div>
                      <div className="font-bold text-lg">{country}</div>
                      <div className="text-sm text-muted-foreground">Research Site</div>
                    </div>
                  </div>
                  <Badge className="bg-success text-success-foreground hover:bg-success/90 h-7 px-3">
                    {trial.status}
                  </Badge>
                </div>
              ))}
            </div>
          </Card>
        </div>

        {/* Sidebar */}
        <div className="space-y-6">
          <Card className="p-6 border-border/60 shadow-sm">
            <h3 className="font-bold mb-4 text-lg">Contact Information</h3>
            <div className="space-y-4 p-4 bg-muted/30 rounded-xl mb-4 border border-border/50">
              <div className="space-y-1">
                <div className="text-xs font-bold text-muted-foreground uppercase tracking-wider">Primary Contact</div>
                {/* ── UPDATED: trial.contact may be null in API */}
                <div className="font-medium">{trial.contact || "Contact via trial coordinator"}</div>
              </div>
            </div>
            <Button 
              className="w-full font-bold h-11 rounded-xl shadow-sm cursor-pointer" 
              onClick={() => {
                if (!isAuthenticated) {
                  openAuthModal("Sign in to your Voche account to contact the trial team.");
                  return;
                }
                handleConnect();
              }} 
              disabled={isConnected}
            >
              {isConnected ? "Request Sent" : "Contact Trial Team"}
            </Button>
          </Card>

          {/* Related Trials */}
          <Card className="p-6 border-border/60 shadow-sm">
            <h3 className="font-bold mb-4 text-lg">Related Trials</h3>
            <div className="space-y-3">
              {relatedTrials.length === 0 ? (
                <p className="text-sm text-muted-foreground">No related trials found.</p>
              ) : (
                relatedTrials.map((relatedTrial) => (
                  <Link key={relatedTrial.trial_id} to={`/trials/${relatedTrial.trial_id}`}
                    className="group block p-4 bg-card border rounded-xl hover:shadow-md hover:border-primary/30 transition-all">
                    <div className="flex items-center justify-between mb-2">
                      <Badge variant="outline" className="text-[10px] font-semibold text-muted-foreground bg-muted/50 uppercase tracking-wide">
                        {relatedTrial.phase}
                      </Badge>
                      <ChevronRight size={16} className="text-muted-foreground group-hover:text-primary-color transition-colors group-hover:translate-x-1 duration-200" />
                    </div>
                    <div className="font-bold text-sm line-clamp-2 leading-snug group-hover:text-primary-color transition-colors">
                      {relatedTrial.title}
                    </div>
                  </Link>
                ))
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}