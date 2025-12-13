const API = "http://localhost:8000";

/*** 1) Upload & Analyze ***/
document.getElementById("uploadBtn").onclick = async () => {
    const f = document.getElementById("fileInput").files[0];
    if (!f) return alert("Please select a file");

    const fd = new FormData();
    fd.append("file", f);

    document.getElementById("analysis").textContent = "Analyzing…";

    const res = await fetch(API + "/upload-analyze", { method: "POST", body: fd });
    const j = await res.json();

    document.getElementById("analysis").textContent = JSON.stringify(j.features, null, 2);

    const playlist = j.similar_playlist?.length ? j.similar_playlist : j.itunes_playlist;
    const list = document.getElementById("searchResults");
    list.innerHTML = "";

    playlist.forEach(r => {
        const li = document.createElement("li");
        li.innerHTML = `
            <img src="${r.artworkUrl100}">
            <div>
                <strong>${r.trackName}</strong><br>
                ${r.artistName}
            </div>
            <audio controls src="${r.previewUrl}" style="margin-left:auto"></audio>
        `;
        list.appendChild(li);
    });
};

/*** 2) Search Artist ***/
document.getElementById("searchBtn").onclick = async () => {
    const q = document.getElementById("artistQuery").value;
    const fd = new FormData();
    fd.append("q", q);

    const res = await fetch(API + "/search-artist", { method: "POST", body: fd });
    const j = await res.json();

    const list = document.getElementById("artistResults");
    list.innerHTML = "";

    j.results.forEach(r => {
        const li = document.createElement("li");
        li.innerHTML = `
            <img src="${r.artworkUrl100}">
            <div>
                <strong>${r.trackName}</strong><br>
                ${r.artistName}
            </div>
            <audio controls src="${r.previewUrl}" style="margin-left:auto"></audio>
        `;
        list.appendChild(li);
    });
};

/*** 3) DJ Mix ***/
document.getElementById("mixBtn").onclick = async () => {
    const f1 = document.getElementById("file1").files[0];
    const f2 = document.getElementById("file2").files[0];
    if (!f1 || !f2) return alert("Select both files");

    const fd = new FormData();
    fd.append("file1", f1);
    fd.append("file2", f2);

    const res = await fetch(API + "/dj-mix", { method: "POST", body: fd });
    if (!res.ok) return alert("DJ Mix Failed");

    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    document.getElementById("mixPlayer").src = url;
};

/*** 4) Moodboard ***/
document.getElementById("moodBtn").onclick = async () => {
    const files = document.getElementById("moodFiles").files;
    if (!files.length) return alert("Upload at least 1 file");

    const fd = new FormData();
    for (let f of files) fd.append("files", f);

    const res = await fetch(API + "/moodboard", { method: "POST", body: fd });
    const j = await res.json();

    const mood = document.getElementById("moodboard");
    mood.innerHTML = "";

    j.mood_tiles.forEach(url => {
        const div = document.createElement("div");
        div.className = "mood-tile";
        div.style.backgroundImage = `url('${url}')`;
        mood.appendChild(div);
    });
};
