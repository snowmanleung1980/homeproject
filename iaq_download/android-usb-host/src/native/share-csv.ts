/**
 * Cap field CSV export: Filesystem Cache + Share (plan §0 R3.3).
 * Do not use navigator.share({ files }) here.
 */

import { Directory, Encoding, Filesystem } from "@capacitor/filesystem";
import { Share } from "@capacitor/share";

export interface ShareableCsv {
  filename: string;
  text: string;
}

export async function shareCsvViaFilesystem(file: ShareableCsv): Promise<void> {
  const path = `iaq-export/${file.filename}`;
  await Filesystem.mkdir({
    path: "iaq-export",
    directory: Directory.Cache,
    recursive: true,
  }).catch(() => {
    /* already exists */
  });

  await Filesystem.writeFile({
    path,
    data: file.text,
    directory: Directory.Cache,
    encoding: Encoding.UTF8,
  });

  const uri = await Filesystem.getUri({
    path,
    directory: Directory.Cache,
  });

  await Share.share({
    title: file.filename,
    url: uri.uri,
    dialogTitle: file.filename,
  });
}

export async function shareAllCsv(files: ShareableCsv[]): Promise<void> {
  for (const file of files) {
    await shareCsvViaFilesystem(file);
  }
}
