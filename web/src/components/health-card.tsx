import { CircleAlert, CircleCheck, CircleX } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { HealthResult } from "@/lib/health";

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="text-muted-foreground text-sm">{label}</dt>
      <dd className="font-mono text-sm">{value}</dd>
    </div>
  );
}

export function HealthCard({ result }: { result: HealthResult }) {
  const checked = new Date(result.checkedAt).toISOString().replace("T", " ").slice(0, 19);

  if (result.state === "unreachable") {
    return (
      <Card className="w-full max-w-md" data-testid="health-card">
        <CardHeader>
          <div className="flex flex-col gap-1.5">
            <CardTitle>API</CardTitle>
            <CardDescription>The API did not answer.</CardDescription>
          </div>
          <Badge variant="destructive">
            <CircleX aria-hidden /> unreachable
          </Badge>
        </CardHeader>
        <CardContent>
          <dl className="divide-y">
            <Row label="Tried" value={result.apiUrl} />
            <Row label="Error" value={result.message} />
          </dl>
          <p className="text-muted-foreground mt-4 text-sm">
            Start it with <code className="font-mono">make api</code>, then reload.
          </p>
        </CardContent>
        <CardFooter>Checked {checked} UTC</CardFooter>
      </Card>
    );
  }

  const { health } = result;
  const ok = health.status === "ok";
  return (
    <Card className="w-full max-w-md" data-testid="health-card">
      <CardHeader>
        <div className="flex flex-col gap-1.5">
          <CardTitle>{health.name}</CardTitle>
          <CardDescription>
            {ok ? "The API and its database are up." : "The API is up but its database is not."}
          </CardDescription>
        </div>
        <Badge variant={ok ? "success" : "destructive"}>
          {ok ? <CircleCheck aria-hidden /> : <CircleAlert aria-hidden />} {health.status}
        </Badge>
      </CardHeader>
      <CardContent>
        <dl className="divide-y">
          <Row label="Database" value={health.database} />
          <Row label="Version" value={health.version} />
          <Row label="Environment" value={health.environment} />
          <Row label="API" value={result.apiUrl} />
        </dl>
      </CardContent>
      <CardFooter>Checked {checked} UTC</CardFooter>
    </Card>
  );
}
