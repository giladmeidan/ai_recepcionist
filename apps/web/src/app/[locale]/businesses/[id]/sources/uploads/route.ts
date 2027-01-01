import { startUploadRoute, type UploadParams } from "../../../../../../sources/upload-routes";

// Starts the upload of a document (T378): a name and a size in, the source and a signed address out. No byte of the
// file comes here. All of it is in `sources/upload-routes.ts`. Under `[locale]`, so the proxy refreshes the session
// cookie before the handler reads it.
export async function POST(
  request: Request,
  { params }: { params: Promise<UploadParams> },
): Promise<Response> {
  return startUploadRoute(request, await params);
}
