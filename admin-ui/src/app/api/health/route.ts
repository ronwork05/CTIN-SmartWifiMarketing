import { NextResponse } from "next/server";
import type { HealthPayload } from "@/lib/types";

export const dynamic = "force-dynamic";

export function GET() {
  const payload: HealthPayload = {
    status: "ok",
    service: "swm-admin-ui",
    timestamp_utc: new Date().toISOString(),
  };
  return NextResponse.json(payload, {
    status: 200,
    headers: {
      "Cache-Control": "no-store, no-cache, must-revalidate",
    },
  });
}
