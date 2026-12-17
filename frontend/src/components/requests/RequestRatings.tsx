import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, Star } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../ui/button';
import { Card } from '../ui/card';
import { Textarea } from '../ui/textarea';
import { requestService } from '../../services/requestService';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import type { RequestPerson } from '../../types/requests';
import { cn } from '../../lib/utils';

function Stars({ value, label }: { value: number; label?: string }) {
  return (
    <span className="inline-flex items-center gap-0.5" role="img" aria-label={label ?? `${value} out of 5`}>
      {[1, 2, 3, 4, 5].map(n => (
        <Star key={n} size={16} aria-hidden="true"
              className={n <= value ? 'fill-amber-400 text-amber-500' : 'text-muted-foreground/40'} />
      ))}
    </span>
  );
}

function RateForm({ requestId, person }: { requestId: string; person: RequestPerson }) {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const [rating, setRating] = useState(0);
  const [comment, setComment] = useState('');
  const save = useMutation({
    mutationFn: () => requestService.rate(requestId, person.id as string, rating, comment),
    onSuccess: () => {
      toast.success(`Thank you. ${person.display_name} has been told.`);
      queryClient.invalidateQueries({ queryKey: ['requests'] });
    },
    onError: (error) => handleError(error, 'Your rating could not be saved.'),
  });

  return (
    <Card className="p-4 space-y-3 border-border/60">
      <p className="font-medium">How did it go with {person.display_name}?</p>
      <div role="radiogroup" aria-label={`Rating for ${person.display_name}`} className="flex gap-1">
        {[1, 2, 3, 4, 5].map(n => (
          <button
            key={n}
            type="button"
            role="radio"
            aria-checked={rating === n}
            aria-label={`${n} out of 5`}
            onClick={() => setRating(n)}
            className="p-1 rounded cursor-pointer hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <Star size={24} className={cn(n <= rating ? 'fill-amber-400 text-amber-500' : 'text-muted-foreground/50')} />
          </button>
        ))}
      </div>
      <Textarea
        rows={2}
        maxLength={1000}
        value={comment}
        onChange={e => setComment(e.target.value)}
        placeholder="A short comment (optional). Both of you and the VOCHE Team can see it."
        aria-label={`Comment for ${person.display_name}`}
      />
      <Button size="sm" className="cursor-pointer" disabled={rating === 0 || save.isPending} onClick={() => save.mutate()}>
        {save.isPending && <Loader2 className="animate-spin" />} Send rating
      </Button>
    </Card>
  );
}

/** Ratings once a Request has closed: the author and each matched person rate each other. */
export function RequestRatings({ requestId }: { requestId: string }) {
  const feedback = useQuery({
    queryKey: ['requests', 'feedback', requestId],
    queryFn: () => requestService.feedback(requestId),
    retry: false,
  });
  if (feedback.isLoading || feedback.isError || !feedback.data) return null;
  const { items, to_rate } = feedback.data;
  if (items.length === 0 && to_rate.length === 0) return null;

  return (
    <section aria-labelledby="ratings-heading" className="space-y-3">
      <h2 id="ratings-heading" className="text-xl font-bold">Ratings</h2>
      {to_rate.map(person => <RateForm key={person.id} requestId={requestId} person={person} />)}
      {items.length > 0 && (
        <ul className="space-y-2">
          {items.map(item => (
            <li key={item.id} className="rounded-xl border border-border p-3 space-y-1">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-medium">{item.from_user?.display_name ?? 'A member'}</span>
                <span className="text-muted-foreground">rated</span>
                <span className="font-medium">{item.to_user?.display_name ?? 'a member'}</span>
                <Stars value={item.rating} />
              </div>
              {item.comment && <p className="text-sm text-foreground/80">{item.comment}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
