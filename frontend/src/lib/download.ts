/** Hands a file the page already holds to the browser's download, then lets go of it. */
export function saveBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  link.rel = 'noopener'
  document.body.append(link)
  link.click()
  link.remove()
  // The download has started by the next task; releasing sooner can cancel it in some browsers.
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000)
}
