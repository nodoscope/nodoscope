import { type TextKey, t } from '../i18n'

// What people have as well, and how they can make something of it that Nodoscope reads.

const KINDS: [TextKey, string][] = [
  ['files.advice.microscope', '.czi .lif .nd2 .oib .oif .oir .vsi .ims .lsm .dv .zvi .svs .ndpi .scn .mrxs'],
  ['files.advice.raw', '.dng .cr2 .cr3 .nef .arw .orf .rw2 .raf .pef .srw'],
  ['files.advice.photo', '.heic .heif .avif .webp .gif'],
  ['files.advice.map', '.ecw .sid .jp2 .img .vrt'],
  ['files.advice.video', '.mp4 .mov .avi .mkv .mts .m4v .wmv'],
]

export const endingOf = (name: string): string => /\.[^.]*$/.exec(name)?.[0].toLowerCase() ?? ''

/** For files instead of images. `endings`: the most frequent ones first. null: there is nothing to say about them */
export function adviceFor(endings: string[]): string | null {
  for (const ending of endings.filter(Boolean)) {
    const [text, all] = KINDS.find((kind) => kind[1].split(' ').includes(ending)) ?? []
    const kinds = endings.filter((each) => all?.split(' ').includes(each))
    if (text) return t(text, { kinds: kinds.join(', ') })
  }
  return null
}
