export function element<T extends HTMLElement = HTMLElement>(id: string) {
  const node = document.getElementById(id)
  if (!node) throw Error('缺少页面元素 #' + id)
  return node as T
}
export const input = (id: string) => element<HTMLInputElement>(id)
export const select = (id: string) => element<HTMLSelectElement>(id)
export const button = (id: string) => element<HTMLButtonElement>(id)

export function options(id: string, items: [string, string][], preferred?: string) {
  const box = select(id)
  box.replaceChildren(
    ...items.map(([value, label]) => {
      const option = new Option(label, value)
      option.title = label
      return option
    }),
  )
  if (preferred && items.some(([v]) => v === preferred)) box.value = preferred
  return box.value
}
