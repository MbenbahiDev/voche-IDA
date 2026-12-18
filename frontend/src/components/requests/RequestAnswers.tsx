import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, FileText, Loader2, MessagesSquare, Sparkles, Star, Undo2, X } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../ui/button';
import { Card } from '../ui/card';
import { Skeleton } from '../ui/skeleton';
import { TrustBadge } from '../blocks/TrustBadge';
import { AnswerStatusBadge } from './RequestBadges';
import { ReportButton } from '../blocks/ReportButton';
import { MessageButton } from '../messaging/MessageButton';
import { MESSAGING_KEY } from '../../hooks/useMessaging';
import { messagingService } from '../../services/messagingService';
import { requestService } from '../../services/requestService';
import { openPrivateFile } from '../../lib/privateLinks';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import type { AnswerDecision, MarketRequest, RequestAnswer } from '../../types/requests';
import { LISTED_STATUSES } from '../../types/requests';
import { fileSize } from '../../utils/requests';

const DECISION_DONE: Record<AnswerDecision, string> = {
  shortlist: 'Added to your shortlist',
  match: 'Matched. They have been told.',
  unmatch: 'Match undone',
  decline: 'Answer declined. They have been told.',
};

interface RequestAnswersProps {
  request: MarketRequest;
  /** The author chooses; the VOCHE Team can point the author to a good answer. */
  mode: 'author' | 'staff';
}

/** The answers to a Request, for its author and the VOCHE Team. */
export function RequestAnswers({ request, mode }: RequestAnswersProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const answers = useQuery({
    queryKey: ['requests', 'answers', request.id],
    queryFn: () => requestService.answers(request.id),
  });
  const listed = LISTED_STATUSES.includes(request.status);
  const placesLeft = request.participants_needed - request.matched_count;

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['requests'] });

  const decide = useMutation({
    mutationFn: ({ answer, decision }: { answer: RequestAnswer; decision: AnswerDecision }) =>
      requestService.decide(request.id, answer.id, decision),
    onSuccess: (_, { decision }) => {
      toast.success(DECISION_DONE[decision]);
      refresh();
    },
    onError: (error) => handleError(error, 'That could not be saved.'),
  });

  const suggest = useMutation({
    mutationFn: (answer: RequestAnswer) => requestService.suggest(request.id, answer.id),
    onSuccess: () => {
      toast.success('Suggested to the author');
      refresh();
    },
    onError: (error) => handleError(error, 'The suggestion could not be saved.'),
  });

  // The author's group chat for this Request, if there is one
  const chats = useQuery({
    queryKey: [...MESSAGING_KEY, 'list'],
    queryFn: messagingService.chats,
    enabled: mode === 'author',
  });
  const groupChat = chats.data?.find(c => c.channel_type === 'group_chat' && c.request?.id === request.id);
  const startGroup = useMutation({
    mutationFn: (memberIds: string[]) => messagingService.createGroup(request.id, memberIds),
    onSuccess: chat => {
      queryClient.invalidateQueries({ queryKey: MESSAGING_KEY });
      navigate(`/messages?chat=${chat.id}`);
    },
    onError: (error) => handleError(error, 'The group chat could not be started.'),
  });

  const openFile = (answer: RequestAnswer, fileId: string) => {
    openPrivateFile(() => requestService.answerFileLink(request.id, answer.id, fileId))
      .catch(error => handleError(error, 'The file could not be opened.'));
  };

  const busy = (answer: RequestAnswer) =>
    (decide.isPending && decide.variables?.answer.id === answer.id) || (suggest.isPending && suggest.variables?.id === answer.id);

  if (answers.isLoading) {
    return <div className="space-y-3">{[0, 1].map(i => <Skeleton key={i} className="h-32 w-full rounded-xl" />)}</div>;
  }
  if (answers.isError) {
    return <p className="text-sm text-muted-foreground">The answers couldn't be loaded.</p>;
  }
  const items = answers.data ?? [];

  return (
    <section aria-labelledby="answers-heading" className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="answers-heading" className="text-xl font-bold">
          Answers <span className="text-muted-foreground font-normal">({items.length})</span>
        </h2>
        <p className="text-sm text-muted-foreground">
          {request.matched_count} of {request.participants_needed} {request.participants_needed === 1 ? 'place' : 'places'} filled
        </p>
      </div>
      {mode === 'author' && (() => {
        const matched = (answers.data ?? []).filter(a => a.status === 'matched' && a.responder?.id).map(a => a.responder!.id as string);
        if (groupChat) {
          return (
            <Button size="sm" variant="outline" className="cursor-pointer" onClick={() => navigate(`/messages?chat=${groupChat.id}`)}>
              <MessagesSquare /> Open the group chat
            </Button>
          );
        }
        return matched.length > 0 ? (
          <Button size="sm" variant="outline" className="cursor-pointer" disabled={startGroup.isPending} onClick={() => startGroup.mutate(matched)}>
            {startGroup.isPending ? <Loader2 className="animate-spin" /> : <MessagesSquare />}
            Start a group chat with the {matched.length === 1 ? 'person' : `${matched.length} people`} you matched
          </Button>
        ) : null;
      })()}
      {mode === 'author' && listed && (
        <p className="text-sm text-muted-foreground">
          Shortlist the answers you like, then match the people you choose. When every place is filled, the Request closes
          and everyone who answered is told.
        </p>
      )}

      {items.length === 0 ? (
        <Card className="p-6 text-center text-sm text-muted-foreground border-dashed">No answers yet.</Card>
      ) : (
        <ul className="space-y-3">
          {items.map(answer => (
            <li key={answer.id}>
              <Card className="p-4 space-y-3 border-border/60">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">{answer.responder?.display_name ?? 'A member'}</span>
                  <TrustBadge label={answer.responder?.trust_label} />
                  <AnswerStatusBadge status={answer.status} />
                  {answer.suggested_by_voche_team && (
                    <span className="inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold bg-purple-500/10 text-purple-800 dark:text-purple-300">
                      <Sparkles size={12} aria-hidden="true" /> Suggested by the VOCHE Team
                    </span>
                  )}
                  <span className="ml-auto text-xs text-muted-foreground">{new Date(answer.created_at).toLocaleDateString()}</span>
                </div>
                <p className="text-sm whitespace-pre-line">{answer.pitch_text}</p>
                {answer.availability && (
                  <p className="text-sm"><span className="font-medium">Available:</span> {answer.availability}</p>
                )}
                {answer.files.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {answer.files.map(file => (
                      <Button key={file.id} variant="outline" size="sm" className="cursor-pointer" onClick={() => openFile(answer, file.id)}>
                        <FileText /> {file.file_name} <span className="text-xs text-muted-foreground">{fileSize(file.file_size)}</span>
                      </Button>
                    ))}
                  </div>
                )}

                {mode === 'author' && answer.responder?.id && (
                  <div className="flex flex-wrap items-center gap-2">
                    {answer.status !== 'withdrawn' && (
                      <MessageButton userId={answer.responder.id} requestId={request.id} variant="ghost" />
                    )}
                    <ReportButton type="user" id={answer.responder.id} iconOnly />
                  </div>
                )}

                {listed && mode === 'author' && answer.status !== 'declined' && answer.status !== 'withdrawn' && (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {answer.status === 'submitted' && (
                      <Button size="sm" variant="outline" className="cursor-pointer" disabled={busy(answer)}
                              onClick={() => decide.mutate({ answer, decision: 'shortlist' })}>
                        <Star /> Shortlist
                      </Button>
                    )}
                    {(answer.status === 'submitted' || answer.status === 'shortlisted') && (
                      <>
                        <Button size="sm" className="cursor-pointer" disabled={busy(answer) || placesLeft <= 0}
                                onClick={() => decide.mutate({ answer, decision: 'match' })}>
                          {busy(answer) ? <Loader2 className="animate-spin" /> : <Check />} Match
                        </Button>
                        <Button size="sm" variant="ghost" className="cursor-pointer" disabled={busy(answer)}
                                onClick={() => decide.mutate({ answer, decision: 'decline' })}>
                          <X /> Decline
                        </Button>
                      </>
                    )}
                    {answer.status === 'matched' && (
                      <Button size="sm" variant="outline" className="cursor-pointer" disabled={busy(answer)}
                              onClick={() => decide.mutate({ answer, decision: 'unmatch' })}>
                        <Undo2 /> Undo match
                      </Button>
                    )}
                  </div>
                )}

                {listed && mode === 'staff' && !answer.suggested_by_voche_team
                  && (answer.status === 'submitted' || answer.status === 'shortlisted') && (
                  <Button size="sm" variant="outline" className="cursor-pointer" disabled={busy(answer)}
                          onClick={() => suggest.mutate(answer)}>
                    <Sparkles /> Suggest to the author
                  </Button>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
