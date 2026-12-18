/**
 * Incremental Server-Sent Events parser.
 *
 * Handles frames split across network chunks, CRLF / CR / LF line endings,
 * multi-line `data:` fields, `:` comment keepalives and multiple frames per
 * chunk. `EventSource` cannot attach an Authorization header, so the stream is
 * consumed via `fetch()` and parsed here.
 */

export interface SseFrame {
  id: string | null
  event: string | null
  data: string
}

const LINE_BREAK = /\r\n|\r|\n/

export class SseParser {
  private buffer = ''

  private pendingId: string | null = null

  private pendingEvent: string | null = null

  private dataLines: string[] = []

  /** Feed a decoded chunk and receive every frame completed by it. */
  push(chunk: string): SseFrame[] {
    this.buffer += chunk
    const frames: SseFrame[] = []
    let match = LINE_BREAK.exec(this.buffer)
    while (match) {
      // A trailing CR may be the first half of a CRLF split across chunks.
      if (match[0] === '\r' && match.index === this.buffer.length - 1) {
        break
      }
      const line = this.buffer.slice(0, match.index)
      this.buffer = this.buffer.slice(match.index + match[0].length)
      const frame = this.processLine(line)
      if (frame) {
        frames.push(frame)
      }
      match = LINE_BREAK.exec(this.buffer)
    }
    return frames
  }

  /** Flush a trailing partial line (stream end) and dispatch any pending frame. */
  flush(): SseFrame[] {
    const frames: SseFrame[] = []
    if (this.buffer.length > 0) {
      const frame = this.processLine(this.buffer)
      this.buffer = ''
      if (frame) {
        frames.push(frame)
      }
    }
    const last = this.dispatch()
    if (last) {
      frames.push(last)
    }
    return frames
  }

  private processLine(line: string): SseFrame | null {
    if (line === '') {
      return this.dispatch()
    }
    if (line.startsWith(':')) {
      return null
    }
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) {
      value = value.slice(1)
    }
    switch (field) {
      case 'data':
        this.dataLines.push(value)
        break
      case 'event':
        this.pendingEvent = value
        break
      case 'id':
        if (!value.includes('\u0000')) {
          this.pendingId = value
        }
        break
      case 'retry':
        break
      default:
        break
    }
    return null
  }

  private dispatch(): SseFrame | null {
    const data = this.dataLines.join('\n')
    const frame: SseFrame | null =
      this.dataLines.length > 0 ? { id: this.pendingId, event: this.pendingEvent, data } : null
    this.dataLines = []
    this.pendingEvent = null
    if (frame === null) {
      this.pendingId = null
    }
    return frame
  }
}
