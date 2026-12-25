import { types, upload } from '../data/api'
import type { UploadStage } from '../data/api'
import { button, element as el, input, select, options } from './dom'
import { styles } from './format'

export function manage(open: boolean) {
  el('management').hidden = !open
  button('manage').ariaExpanded = String(open)
  if (open) el('management').scrollTop = 0
}

let configured = false
export async function bindUpload() {
  if (configured) return
  configured = true
  const form = el<HTMLFormElement>('upload'),
    controls = el<HTMLFieldSetElement>('fileControls')
  const drop = el('drop'),
    picker = input('uploadFile'),
    submit = button('submitUpload')
  const status = el('uploadStatus'),
    steps = el('stepsUpload')
  const labels = ['上传', '排队', '预处理', '发布']
  const stages: UploadStage[] = ['uploading', 'queued', 'processing', 'published']
  let selected: File | undefined,
    step = 0

  function report(stage: UploadStage | 'failed', message: string) {
    if (stage !== 'failed' && stage !== 'pending') step = stages.indexOf(stage)
    steps.hidden = false
    Array.from(steps.children).forEach((li, i) => {
      const failed = i === step && stage === 'failed'
      li.textContent = failed ? '失败' : labels[i]
      li.className = failed
        ? 'failed'
        : i < step || stage === 'published'
          ? 'done'
          : i === step
            ? 'active'
            : ''
      if (i === step) li.setAttribute('aria-current', 'step')
      else li.removeAttribute('aria-current')
    })
    form.dataset.state = stage
    status.textContent = message
    submit.textContent =
      stage === 'failed'
        ? '重新上传'
        : stage === 'published'
          ? '已发布'
          : stage === 'pending'
            ? '等待发布'
            : '处理中…'
    if (stage === 'uploading') submit.textContent = '上传中…'
    if (stage === 'published') button('refresh').classList.add('update')
  }
  function choose(files: FileList | null) {
    if (controls.disabled || !files?.length) return
    const file = files.length === 1 ? files[0] : undefined
    selected = file && file.size > 0 ? file : undefined
    form.dataset.state = 'ready'
    status.textContent = selected ? '' : !file ? '请一次选择一个文件' : '文件为空'
    steps.hidden = true
    el('fileName').textContent = selected?.name ?? '重新选择文件'
    el('fileName').title = selected?.name ?? ''
    el('fileSize').textContent = selected
      ? selected.size >= 1048576
        ? (selected.size / 1048576).toFixed(1) + ' MiB'
        : Math.ceil(selected.size / 1024) + ' KiB'
      : '单个 NetCDF 文件'
    submit.disabled = !selected
    submit.textContent = '上传文件'
  }
  picker.onchange = () => {
    choose(picker.files)
    picker.value = ''
  }
  drop.ondragover = (e) => {
    e.preventDefault()
    if (!controls.disabled) drop.classList.add('dragging')
  }
  drop.ondragleave = () => drop.classList.remove('dragging')
  drop.ondrop = (e) => {
    e.preventDefault()
    drop.classList.remove('dragging')
    choose(e.dataTransfer?.files ?? null)
  }
  let list
  try {
    list = await types()
  } catch {
    configured = false
    status.textContent = '上传分类暂不可用，请重新打开管理面板'
    return
  }
  if (!list.length) {
    configured = false
    status.textContent = '暂无可用的上传分类'
    return
  }
  status.textContent = ''
  options(
    'uploadDataset',
    list.map((t) => [t.dataset_id, styles[t.variable]?.label ?? t.variable]),
  )
  controls.disabled = false
  form.onsubmit = async (e) => {
    e.preventDefault()
    if (!selected || controls.disabled || submit.disabled) return
    controls.disabled = true
    // A refresh would discard the current polling task.
    button('refresh').disabled = button('reset').disabled = true
    try {
      await upload(select('uploadDataset').value, selected, report)
      submit.disabled = true
    } catch (error) {
      report('failed', (error as Error).message)
    } finally {
      controls.disabled = false
      button('refresh').disabled = button('reset').disabled = false
    }
  }
}
