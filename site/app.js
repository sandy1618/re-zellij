const modal = document.querySelector('dialog')
const video = modal.querySelector('video')
document.querySelector('#watch').onclick = event => {
  event.preventDefault()
  modal.showModal()
  video.play().catch(() => {})
}
modal.onclose = () => {
  video.pause()
  video.currentTime = 0
}
modal.onclick = event => {
  if (event.target === modal) modal.close()
}
const copy = document.querySelector('#copy')
const command = document.querySelector('#cmd')
copy.onclick = async () => {
  try {
    await navigator.clipboard.writeText(command.textContent)
    copy.textContent = 'Copied!'
  } catch {
    const selection = window.getSelection()
    selection.selectAllChildren(command)
    copy.textContent = 'Selected'
  }
  setTimeout(() => { copy.textContent = 'Copy' }, 2200)
}
