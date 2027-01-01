import {
  finishUploadRoute,
  type FinishParams,
} from "../../../../../../../../sources/upload-routes";

// Says the file of an upload is in storage (T378). All of it is in `sources/upload-routes.ts`.
export async function POST(
  request: Request,
  { params }: { params: Promise<FinishParams> },
): Promise<Response> {
  return finishUploadRoute(request, await params);
}
