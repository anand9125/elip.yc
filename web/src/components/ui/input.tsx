import * as React from "react";

import { cn } from "@/lib/utils";

function Input({ className, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      data-slot="input"
      className={cn(
        "border-input bg-card placeholder:text-muted-foreground h-11 w-full min-w-0 rounded-xl border px-3.5 text-base transition-colors focus-visible:outline-ring focus-visible:outline-2 focus-visible:outline-offset-1 disabled:opacity-50 aria-invalid:border-destructive",
        className,
      )}
      {...props}
    />
  );
}

export { Input };
