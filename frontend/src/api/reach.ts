type Ears = { hear: (news: string) => void; end: () => void }

/** How this page reaches its server. The demo on the web site has none, and puts something else here (src/demo/). */
export const reach = {
  ask: (address: string, init?: RequestInit): Promise<Response> => fetch(address, init),
  /** Until the returned function is called */
  listen: (address: string, { hear, end }: Ears): (() => void) => {
    const socket = new WebSocket(address)
    socket.onmessage = ({ data }) => hear(data)
    socket.onclose = end
    return () => socket.close()
  },
  /** Where the browser finds what it loads by itself: pictures, pages and files */
  place: (address: string): string => address,
  /** The folder of the manual */
  manual: '/manual/',
}
