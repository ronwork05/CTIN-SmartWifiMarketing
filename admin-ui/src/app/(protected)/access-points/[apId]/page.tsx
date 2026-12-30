import { AccessPointDetailView } from "@/components/nms/AccessPointDetailView";

export default async function AccessPointDetailPage({
  params,
}: {
  params: Promise<{ apId: string }>;
}) {
  const { apId } = await params;
  return <AccessPointDetailView apId={apId} />;
}
