import { computed, ref, shallowRef, watch } from 'vue'
import { types, upload, type UploadStage } from '../data/api'
import { styles } from './format'
import { useControls } from '../stores/controls'
const stages: UploadStage[] = ['uploading', 'queued', 'processing', 'published']
const buttons = {
  ready: '上传文件',
  uploading: '上传中…',
  queued: '处理中…',
  processing: '处理中…',
  published: '已发布',
  pending: '等待发布',
  failed: '重新上传',
}
export function useUpload() {
  const ui = useControls()
  const choices = shallowRef<{ id: string; label: string }[]>([])
  const category = ref(''),
    message = ref(''),
    busy = ref(false),
    dragging = ref(false)
  const selected = shallowRef<File>()
  const disabled = computed(() => busy.value || !choices.value.length)
  const stage = ref<keyof typeof buttons>('ready'),
    step = ref(0)
  const size = computed(() => {
    const n = selected.value?.size
    return !n
      ? '单个 NetCDF 文件'
      : n >= 1048576
        ? (n / 1048576).toFixed(1) + ' MiB'
        : Math.ceil(n / 1024) + ' KiB'
  })
  let loading = false
  watch(
    () => ui.management,
    async (open) => {
      if (!open || loading || choices.value.length) return
      loading = true
      try {
        choices.value = (await types()).map((t) => ({
          id: t.dataset_id,
          label: styles[t.variable]?.label ?? t.variable,
        }))
        category.value = choices.value[0]?.id ?? ''
        message.value = category.value ? '' : '暂无可用的上传分类'
      } catch {
        message.value = '上传分类暂不可用，请重新打开管理面板'
      } finally {
        loading = false
      }
    },
  )
  function choose(files?: FileList | null) {
    dragging.value = false
    if (disabled.value || !files?.length) return
    const file = files.length === 1 ? files[0] : undefined
    selected.value = file && file.size > 0 ? file : undefined
    stage.value = 'ready'
    message.value = selected.value ? '' : !file ? '请一次选择一个文件' : '文件为空'
  }
  function report(next: UploadStage | 'failed', text: string) {
    if (next !== 'failed' && next !== 'pending') step.value = stages.indexOf(next)
    stage.value = next
    message.value = text
  }
  const canSubmit = computed(
    () => !disabled.value && !!selected.value && ['ready', 'failed'].includes(stage.value),
  )
  async function submit() {
    if (!canSubmit.value || !selected.value) return
    busy.value = true
    try {
      await upload(category.value, selected.value, report)
    } catch (e) {
      report('failed', (e as Error).message)
    } finally {
      busy.value = false
    }
  }
  return {
    choices,
    category,
    message,
    busy,
    dragging,
    selected,
    disabled,
    size,
    stage,
    step,
    canSubmit,
    submit,
    choose,
    caption: computed(() => buttons[stage.value]),
  }
}
