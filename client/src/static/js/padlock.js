const API_URL = process.env.API_URL

$('#mainTab a').on('click', function(e) {
  e.preventDefault()
  $(this).tab('show')
})

$('[data-toggle="tooltip"]').tooltip()

const resultLink = document.getElementById('link-results')

const submitButton = document.getElementById('btn-submit')
submitButton.addEventListener('click', function() {
  resultLink.click()
  run()
})

const exampleButton = document.getElementById('btn-example')
exampleButton.addEventListener('click', showExample)

const barcodeFile = document.getElementById('barcodeFile')
const armLength = document.querySelector('#armLength')
const editDist = document.querySelector('#editDist')
const useHamming = document.querySelector('#is_hamming')
const isAbsent = document.querySelector('#is_absent')
const useProbe = document.querySelector('#is_probe')
const allowOverlap = document.querySelector('#is_overlapping')
const colorAmount = document.querySelector('#colorAmount')
const codeLength = document.querySelector('#codeLength')
const targetGenomes = document.getElementById('target-genome')
const targetTabs = document.getElementById('target-tabs')
const padlockTable = document.getElementById('padlocks-table')
const resultContainer = document.getElementById('result-container')
const resultInfo = document.getElementById('result-info')
const resultError = document.getElementById('result-error')
const linkTsv = document.getElementById('link-tsv')
let downloadUrl

// TODO client-side validation
function run() {
  const aLength = Number.parseInt(armLength.value, 10)
  const eDist = Number.parseInt(editDist.value, 10)
  const genome = targetGenomes.querySelector('option:checked').value
  const uh = useHamming.checked
  const iab = isAbsent.checked
  const up = useProbe.checked
  const ao = allowOverlap.checked
  const colorA = Number.parseInt(colorAmount.value, 10)
  const codeL = Number.parseInt(codeLength.value, 10)

  const formData = new FormData()
  if (barcodeFile.files.length > 0) {
    formData.append('barcodeFile', barcodeFile.files[0])
  }
  formData.append('geneText', document.getElementById('geneText').value)
  formData.append('attrGtf', document.getElementById('attrGtf').value)
  formData.append('featGtf', document.getElementById('featGtf').value)
  formData.append('armLength', aLength)
  formData.append('editDist', eDist)
  formData.append('genome', genome)
  formData.append('hamming', uh)
  formData.append('absent', iab)
  formData.append('probe', up)
  formData.append('overlap', ao)
  formData.append('colorAmount', colorA)
  formData.append('codeLength', codeL)
  formData.append('anchorSeq', document.getElementById('anchorSeq').value)
  formData.append('spacerLeft', document.getElementById('spacerLeft').value)
  formData.append('spacerRight', document.getElementById('spacerRight').value)

  hideElement(resultContainer)
  hideElement(resultError)
  if (Number.isNaN(aLength) || aLength < 10 || aLength > 30) {
    showError('Probe arm length needs to be a number in the interval [10, 30]!')
    return
  }
  showElement(resultInfo)

  axios
    .post(`${API_URL}/upload`, formData)
    .then(res => {
      if (res.status === 200) {
        handleSuccess(res.data)
      }
    })
    .catch(err => {
      let errorMessage = String(err)
      if (err.response && err.response.data && Array.isArray(err.response.data.errors)) {
        errorMessage = err.response.data.errors
          .map(error => error.title)
          .join('; ')
      }
      showError(errorMessage)
    })
}

function showError(message) {
  hideElement(resultInfo)
  hideElement(resultContainer)
  showElement(resultError)
  resultError.querySelector('#error-message').textContent = message
}

// Results contain user-provided names and sequences, never insert them as HTML
function esc(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function handleSuccess(data) {
  if (!data || !data.data || !Array.isArray(data.data.columns) || !Array.isArray(data.data.rows)) {
    showError('The result does not contain any padlock probes.')
    return
  }
  hideElement(resultInfo)
  hideElement(resultError)
  showElement(resultContainer)

    // needed in downloadBcf() as well
  downloadUrl = data.url
  linkTsv.href = `${API_URL}/${downloadUrl}/tsv`

  renderPadlockTable(padlockTable, data.data, data.errors)
}

function renderPadlockTable(container, padlocks, messages) {
  const warnings =
    Array.isArray(messages) && messages.length > 0
      ? `<div class="alert alert-warning" role="alert">${messages
          .map(message => esc(message.title))
          .join('<br />')}</div>`
      : ''
  const renderCell = (value, j) => {
    const title = esc(padlocks.columns[j])
    const text = String(value)
    if (/^https:\/\/genome\.ucsc\.edu\/[^\s"'<>]+$/.test(text)) {
      return `<td title="${title}"><a href="${esc(text)}" target="_blank" rel="noopener">Link</a></td>`
    }
    return `<td title="${title}">${esc(text)}</td>`
  }
  const html = `
    ${warnings}
    <table class="table table-sm table-striped table-hover">
      <thead>
        <tr>
          ${padlocks.columns
            .map(title => `<th scope="col">${esc(title)}</th>`)
            .join('')}
        </tr>
      </thead>
      <tbody>
        ${padlocks.rows
          .map(row => `<tr>${row.map(renderCell).join('')}</tr>`)
          .join('')}
      </tbody>
    </table>
  `
  container.innerHTML = html
}

function isDna(seq) {
  const dnaPat = /^[acgt]+$/i
  return dnaPat.test(seq)
}

function ungapped(seq) {
  return seq.replace(/-/g, '')
}

function showExample() {
    var gene = document.getElementById('geneText')
    gene.value = 'ENSDARG00000061385\nENSDARG00000053405\nENSDARG00000007196\n'
    var attr = document.getElementById('attrGtf')
    attr.value = "gene_id"
    var feat = document.getElementById('featGtf')
    feat.value = "exon"
    var editBox = document.getElementById('editDist')
    editBox.value = 1
    var armBox = document.getElementById('armLength')
    armBox.value = 18
    document.getElementById("is_absent").checked = false;
    document.getElementById("is_probe").checked = false;
    document.getElementById("is_overlapping").checked = false;
    document.getElementById("is_hamming").checked = false;
    var selectbox = document.getElementById('genome-select')
    for (var i = 0 ; i < selectbox.options.length ; i++) {
	if (selectbox.options[i].value == 'Danio_rerio.GRCz10.dna.toplevel.fa.gz') {
	    selectbox.selectedIndex = i;
	}
    }
}    

function showElement(element) {
  element.classList.remove('d-none')
}

function hideElement(element) {
  element.classList.add('d-none')
}
