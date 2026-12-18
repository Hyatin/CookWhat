import { NextRequest, NextResponse } from "next/server";
import { siteAuth } from "@/lib/site-auth";

async function handler(request: NextRequest, context: { params: Promise<{ action: string }> }) {
  const { action } = await context.params;
  if (action === "confirmed" && request.method === "GET") {
    return new NextResponse(null, { status: 303, headers: { location: "/cookwhat#sign-in",
      "cache-control": "no-store", "referrer-policy": "no-referrer" } });
  }
  return siteAuth(request, action);
}
export { handler as GET, handler as POST };
