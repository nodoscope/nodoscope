import { useScreen } from '../store/screen'
import { Banners } from './Banners'
import { Messages } from './Messages'

/** What the user should hear about. It is on the canvas, or on the viewer if that takes the whole page. */
export function Notes() {
  const covered = useScreen((screen) => screen.dialog !== null)
  return (
    <>
      <Banners />
      {!covered && <Messages />}
    </>
  )
}
