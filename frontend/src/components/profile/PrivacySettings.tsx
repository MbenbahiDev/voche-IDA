import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Card } from '../ui/card';
import { Skeleton } from '../ui/skeleton';
import { Switch } from '../ui/switch';
import { useAuthContext } from '../../contexts/AuthContext';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { MESSAGING_KEY } from '../../hooks/useMessaging';
import { messagingService } from '../../services/messagingService';
import { userService } from '../../services/userService';
import { MESSAGE_PERMISSIONS } from '../../types/messaging';

/** Only choices the server applies. Who can message me is changed on the Connections page, and shown here. */
export function PrivacySettings() {
    const queryClient = useQueryClient();
    const { user } = useAuthContext();
    const { handleError } = useErrorHandler();
    const messaging = useQuery({ queryKey: [...MESSAGING_KEY, 'settings'], queryFn: messagingService.settings });

    const save = useMutation({
        mutationFn: (show: boolean) => userService.updateProfile({ show_organization: show }),
        onSuccess: (updated) => {
            queryClient.setQueryData(['auth', 'me'], updated);
            toast.success('Saved');
        },
        onError: (error) => handleError(error, 'Your choice could not be saved.'),
    });

    const permission = messaging.data && MESSAGE_PERMISSIONS[messaging.data.message_permission];

    return (
        <Card className="p-6 border-border/60 shadow-sm">
            <div className="mb-6">
                <h3 className="text-lg font-semibold mb-1">Privacy Settings</h3>
                <p className="text-sm text-muted-foreground">Choose what other people can see, and who can write to you.</p>
            </div>
            <div className="space-y-6">
                <div className="flex items-start justify-between gap-4">
                    <div className="space-y-0.5">
                        <div id="show-organization" className="font-medium">Show my organisations</div>
                        <div id="show-organization-hint" className="text-sm text-muted-foreground">
                            List me as a member of my organisations and working groups. Their admins can always see you, and
                            Requests you post for an organisation still show its name.
                        </div>
                    </div>
                    {user ? (
                        <Switch
                            aria-labelledby="show-organization"
                            aria-describedby="show-organization-hint"
                            checked={save.isPending ? save.variables : user.show_organization}
                            disabled={save.isPending}
                            onCheckedChange={(show) => save.mutate(show)}
                        />
                    ) : <Skeleton className="h-6 w-11 shrink-0 rounded-full" />}
                </div>

                <div className="flex items-start justify-between gap-4">
                    <div className="space-y-0.5">
                        <div className="font-medium">Who can start a chat with me</div>
                        {messaging.isLoading ? <Skeleton className="h-5 w-56" /> : (
                            <div className="text-sm text-muted-foreground">
                                {permission ? `${permission.label}. ${permission.hint}` : 'Your current choice could not be loaded.'}
                            </div>
                        )}
                    </div>
                    <Link
                        to="/messages?tab=connections"
                        aria-label="Change who can start a chat with me"
                        className="shrink-0 text-sm font-medium text-primary-color hover:underline"
                    >
                        Change
                    </Link>
                </div>
            </div>
        </Card>
    );
}
