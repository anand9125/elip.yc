"use client";

import { RotateCw } from "lucide-react";

import { Button } from "@/components/ui/button";

export function RetryButton({ onRetry }: { onRetry?: () => void }) {
  return (
    <Button variant="outline" onClick={() => (onRetry ? onRetry() : window.location.reload())}>
      <RotateCw aria-hidden />
      Try again
    </Button>
  );
}
