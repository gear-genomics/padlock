const API_URL = process.env.API_URL

const targetGenomes = document.getElementById('target-genome')

document.addEventListener("DOMContentLoaded", function() {
  const formData = new FormData()
  axios
    .post(`${API_URL}/genomeindex`, formData)
    .then(res => {
	if (res.status === 200) {
          handleSuccess(res.data)
      }
    })
    .catch(err => {
      let errorMessage = err
      if (err.response && err.response.data && Array.isArray(err.response.data.errors)) {
        errorMessage = err.response.data.errors
          .map(error => error.title)
          .join('; ')
      }
      alert("Error loading genomeindex-index: " + errorMessage);
    })
});

function handleSuccess(res) {
  var select = document.createElement('select')
  select.className = 'form-control'
  select.id = 'genome-select'
  for (var i = 0; i < res.length; i++) {
    var option = document.createElement('option')
    option.value = res[i].file
    option.textContent = res[i].name
    if (res[i].preselect == true) {
      option.selected = true
    }
    select.appendChild(option)
  }
  targetGenomes.replaceChildren(select)
}


