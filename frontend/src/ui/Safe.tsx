import { Component, type ReactNode } from 'react'

type Props = {
  children: ReactNode
  /** What stands there if something in it can't be drawn. `again` tries it once more */
  instead: (again: () => void) => ReactNode
  /** What it shows. When that changes, it tries again by itself */
  about?: string
}

/** Without this, React takes the whole page away after a mistake in any part of it. */
export class Safe extends Component<Props, { broken: boolean }> {
  override state = { broken: false }

  static getDerivedStateFromError() {
    return { broken: true }
  }

  override componentDidUpdate(before: Props) {
    if (this.state.broken && before.about !== this.props.about) this.again()
  }

  again = () => this.setState({ broken: false })

  override render() {
    return this.state.broken ? this.props.instead(this.again) : this.props.children
  }
}
