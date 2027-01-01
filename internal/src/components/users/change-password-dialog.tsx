import { useEffect } from "react";
import { useNavigate } from "@tanstack/react-router";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useUserChangePassword } from "@/api/endpoints/users/users";
import type { InternalUserResponse } from "@/api/model";
import { userChangePasswordBodyPasswordMin } from "@/api/zod/users/users.zod";
import { useCurrentUser } from "@/contexts/user-context";
import { getApiErrorMessage } from "@/lib/api-error";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";

const schema = z.object({
  password: z
    .string()
    .min(
      userChangePasswordBodyPasswordMin,
      `Password must be at least ${userChangePasswordBodyPasswordMin} characters`
    ),
});

type FormData = z.infer<typeof schema>;

interface ChangePasswordDialogProps {
  user: InternalUserResponse | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ChangePasswordDialog({
  user,
  open,
  onOpenChange,
}: ChangePasswordDialogProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const currentUser = useCurrentUser();
  const isSelf = currentUser?.id === user?.id;

  const form = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: { password: "" },
    mode: "onTouched",
  });

  useEffect(() => {
    if (open) {
      form.reset({ password: "" });
    }
  }, [open, form]);

  const mutation = useUserChangePassword({
    mutation: {
      onSuccess: () => {
        onOpenChange(false);
        if (isSelf) {
          // Changing your own password bumps token_version and revokes this
          // session on the server, so redirect cleanly to sign in again.
          queryClient.clear();
          toast.success("Password changed — please sign in again");
          navigate({ to: "/login", replace: true });
          return;
        }
        toast.success("Password changed");
      },
      onError: (error) =>
        toast.error(getApiErrorMessage(error, "Failed to change password")),
    },
  });

  const onSubmit = (data: FormData) => {
    if (!user) {
      return;
    }
    mutation.mutate({ userId: user.id, data: { password: data.password } });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Change password</DialogTitle>
          <DialogDescription>
            Set a new password for{" "}
            <span className="font-medium text-foreground">
              {user ? `${user.first_name} ${user.last_name}` : ""}
            </span>
            .
          </DialogDescription>
        </DialogHeader>

        <Form {...form}>
          <form
            onSubmit={form.handleSubmit(onSubmit)}
            className="space-y-4"
            noValidate
          >
            <FormField
              control={form.control}
              name="password"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>New password</FormLabel>
                  <FormControl>
                    <Input
                      type="password"
                      autoComplete="new-password"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <DialogFooter>
              <Button
                type="button"
                variant="ghost"
                onClick={() => onOpenChange(false)}
                disabled={mutation.isPending}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={mutation.isPending}>
                {mutation.isPending ? "Saving..." : "Change password"}
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
