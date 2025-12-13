const API = "http://127.0.0.1:8000";

document.getElementById("uploadBtn").onclick = async () => {
  const f = document.getElementById("fileInput").files[0];
  if(!f) return alert("pick a file");
  const fd = new FormData();
  fd.append("file", f);
  document.getElementById("analysis").textContent = "Processing — this may take a few seconds...";
  try {
    const res = await fetch(API + "/upload-analyze", {method:"POST", body:fd});
    if (!res.ok) {
      const text = await res.text().catch(()=> "");
      throw new Error("Server error: " + res.status + " " + text);
    }
    const j = await res.json();
    document.getElementById("analysis").textContent = JSON.stringify(j.features, null, 2);

    // Show similar playlist if available, otherwise itunes_playlist
    const playlist = j.similar_playlist && j.similar_playlist.length ? j.similar_playlist : j.itunes_playlist;
    const ul = document.getElementById("searchResults");
    ul.innerHTML = "";
    if(!playlist || playlist.length === 0){
      ul.innerHTML = "<li>No playlist results found.</li>";
      return;
    }
    playlist.forEach(r=>{
      const li = document.createElement("li");
      li.innerHTML = `<img src="${r.artworkUrl100 || ''}" /> <strong>${r.trackName || 'Unknown'}</strong> — ${r.artistName || ''} ${r.previewUrl ? `<audio src="${r.previewUrl}" controls></audio>` : ''} ${r.similarity ? ('<span style="margin-left:8px">sim:'+r.similarity.toFixed(3)+'</span>') : ''}`;
      ul.appendChild(li);
    });
  } catch (err) {
    document.getElementById("analysis").textContent = "Error: " + (err.message || err);
    console.error(err);
  }
}

document.getElementById("searchBtn").onclick = async () => {
  const q = document.getElementById("artistQuery").value;
  if(!q) return;
  const fd = new FormData();
  fd.append("file", f);
  fd.append("candidate_limit", "8"); // <<< small number speeds up processing

  try {
    const res = await fetch(API + "/search-artist", {method:"POST", body:fd});
    if(!res.ok) throw new Error("Search failed: " + res.status);
    const j = await res.json();
    const ul = document.getElementById("searchResults");
    ul.innerHTML = "";
    (j.results || []).forEach(r=>{
      const li = document.createElement("li");
      li.innerHTML = `<img src="${r.artworkUrl100 || ''}" /> <strong>${r.trackName || 'Unknown'}</strong> — ${r.artistName || ''} ${r.previewUrl ? `<audio src="${r.previewUrl}" controls></audio>` : ''}`;
      ul.appendChild(li);
    });
  } catch (err) {
    alert("Search error: " + (err.message || err));
    console.error(err);
  }
}

document.getElementById("mixBtn").onclick = async () => {
  const f1 = document.getElementById("file1").files[0];
  const f2 = document.getElementById("file2").files[0];
  if(!f1||!f2) return alert("select two files");
  const fd = new FormData();
  fd.append("file1", f1);
  fd.append("file2", f2);
  try {
    const res = await fetch(API + "/dj-mix", {method:"POST", body:fd});
    if(!res.ok) {
      const t = await res.text().catch(()=>"");
      throw new Error("Mix failed: " + res.status + " " + t);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const player = document.getElementById("mixPlayer");
    player.src = url;
    player.play();
  } catch (err) {
    alert("DJ Mix error: " + (err.message || err));
    console.error(err);
  }
}

document.getElementById("moodBtn").onclick = async () => {
  const files = document.getElementById("moodFiles").files;
  if(files.length < 1) return alert("select files");
  const fd = new FormData();
  for(let i=0;i<files.length;i++) fd.append("files", files[i]);
  try {
    const res = await fetch(API + "/moodboard", {method:"POST", body:fd});
    if(!res.ok) throw new Error("Moodboard failed: " + res.status);
    const j = await res.json();
    document.getElementById("moodOut").textContent = JSON.stringify(j, null, 2);
  } catch (err) {
    alert("Moodboard error: " + (err.message || err));
    console.error(err);
  }
}
