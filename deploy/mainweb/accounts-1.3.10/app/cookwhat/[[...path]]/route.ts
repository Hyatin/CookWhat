import { NextRequest } from "next/server";
import { handleCookProxy } from "@/lib/cook-proxy";

export const dynamic = "force-dynamic";

const BASE = "/cookwhat";

export function GET(req: NextRequest) { return handleCookProxy(req, "GET", BASE); }
export function HEAD(req: NextRequest) { return handleCookProxy(req, "HEAD", BASE); }
export function POST(req: NextRequest) { return handleCookProxy(req, "POST", BASE); }
export function DELETE(req: NextRequest) { return handleCookProxy(req, "DELETE", BASE); }
export function PUT(req: NextRequest) { return handleCookProxy(req, "PUT", BASE); }
export function PATCH(req: NextRequest) { return handleCookProxy(req, "PATCH", BASE); }
export function OPTIONS(req: NextRequest) { return handleCookProxy(req, "OPTIONS", BASE); }
