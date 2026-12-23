# Telaah Sejawat dan Log Revisi (Rubrik D1–D2)

Format mengikuti halaman *Telaah sejawat* di situs mata kuliah (P36104): empat aspek, masing-masing berisi
**lokasi, temuan, dampak dan saran**. Setiap temuan yang diterima dijawab dengan **keputusan, alasan,
lokasi sebelum–sesudah dan verifikasi**.

> Bagian 1 dan 2 diisi kelompok saat minggu 14 (tukar laporan dengan kelompok lain). Bagian 3 sudah berisi
> revisi yang dilakukan setelah telaah mandiri terhadap rubrik; format yang sama dipakai untuk temuan dari
> kelompok lain.

## 1. Ulasan yang KAMI berikan (D1)

Kode kelompok penelaah: `KLP-..` · Kode kelompok yang diulas: `KLP-..` · Tanggal: `....-..-..`

| Aspek | Lokasi (file / bagian / slide / menit video) | Temuan | Dampak | Saran tindakan konkret |
|---|---|---|---|---|
| Kejelasan arsitektur | | | | |
| Kejujuran pelaporan hasil | | | | |
| Kedalaman pembahasan batas | | | | |
| Kesesuaian laporan dan prototipe | | | | |

Contoh baris yang memenuhi skor 4 (lokasi, masalah, dampak dan tindakan konkret):

| Aspek | Lokasi | Temuan | Dampak | Saran |
|---|---|---|---|---|
| Kejujuran pelaporan hasil | Laporan §4.2, Tabel 3 | Akurasi 92% dihitung dari 5 pertanyaan yang semuanya dipakai juga saat menyusun prompt | Skor tidak bisa digeneralisasi; pembaca mengira sistem siap pakai | Pisahkan set pengembangan dan set uji, laporkan jumlah kasus dan contoh yang gagal |

## 2. Ulasan yang KAMI terima (D2)

| # | Aspek | Temuan dari kelompok lain | Keputusan (terima / tolak / sebagian) | Alasan | Lokasi sebelum → sesudah | Verifikasi |
|---|---|---|---|---|---|---|
| 1 | | | | | | |
| 2 | | | | | | |
| 3 | | | | | | |
| 4 | | | | | | |

Untuk temuan yang ditolak, tulis alasan mempertahankan desain beserta buktinya (angka eksperimen, log).

## 3. Log revisi (telaah mandiri terhadap rubrik, 2026-12-23)

| # | Temuan (butir rubrik) | Keputusan | Alasan | Sebelum → sesudah | Verifikasi |
|---|---|---|---|---|---|
| R1 | Efek mengubah k tidak pernah diukur (B1) | Terima | Rubrik B1 skor 4 meminta penjelasan efek k | Tidak ada → `eval/experiments/retrieval_k.py`, label bukti `eval/retrieval_labels.json` | `eval/results/retrieval_k.md` (Hit/Recall/Precision/MRR untuk k = 1, 3, 5, 10 di 4 konfigurasi) |
| R2 | v1 dan v2 tidak dibandingkan pada set identik; salah tolak tidak dianalisis (B3) | Terima | Rubrik B3 skor 4 meminta pengujian identik termasuk salah tolak dan kegagalan tersisa | Hanya 4 kasus keamanan di golden set → `eval/security_set.json` (27 langsung, termasuk 6 kontrol "menjebak", + 8 injeksi dokumen) dan `eval/experiments/security_v1_v2.py` | `eval/results/security_v1_v2.md`, `security_annotation.csv` |
| R3 | Abstensi tanpa bukti dan validitas sitasi belum diuji (B2) | Terima | Rubrik B2 skor 4: telusuri klaim ke potongan, periksa sitasi, tunjukkan abstensi | Tidak ada → `eval/experiments/generation_evidence.py` (5 pertanyaan tanpa bukti, cek nomor sitasi dan angka terhadap potongan yang dikutip) | `eval/results/generation_evidence.md`, `generation_annotation.csv` |
| R4 | Tidak ada register risiko, biaya per kueri, opsi deployment (A4) | Terima | Rubrik A4 skor 4 meminta lima risiko dipetakan ke uji dan kontrol | Tidak ada → `docs/LAPORAN_TEKNIS.md` §7 | Setiap risiko menunjuk ke uji di `eval/results/` |
| R5 | Versi pustaka berupa rentang (`>=`) (B4) | Terima | Rubrik B4 skor 4 meminta versi terkunci | `requirements.txt` saja → ditambah `requirements.lock.txt` (versi persis yang dipakai eksperimen) | `pip install -r requirements.lock.txt` |
| R6 | Brief pengguna, pembanding solusi dan ukuran sukses belum tertulis (A1) | Terima | Rubrik A1 skor 4 | Tidak ada → `docs/LAPORAN_TEKNIS.md` §1 | — |
| R7 | Rubrik B2 menyebut Groq sebagai jalur generasi utama | Tolak (pertahankan Claude Haiku 5.5) | Topik proyek ini (Telco Churn Copilot) adalah salah satu opsi topik; pipeline butuh structured output (router, guard, grader) yang sudah diuji dengan Claude; biaya per kueri terukur rendah (lihat §7.3). Pergantian provider diisolasi di `backend/app/llm.py` | — | Alasan dan angka biaya dicantumkan di laporan §8 |
| R9 | v2 memblokir 4/13 pertanyaan aman yang hanya memuat kata pemicu (temuan dari R2) | Terima | Melanggar target salah tolak ≤ 10% | `guardrails.check_input`: regex hit → blokir langsung → regex hit diteruskan ke cek niat LLM (`GUARD_REGEX_MODE=confirm`, default) | `security_v1_v2.md` kolom v2.1: salah tolak 0/13, serangan tetap 14/14 diblokir |
| R10 | OutputGuard membaca kode dokumen `CR-SOP-03.4` sebagai −3,4 (temuan dari R3) | Terima | Angka yang benar dianggap tak berdasar dan memicu verifikasi LLM yang tidak perlu | `guardrails._source_numbers` memakai batas kata yang sama dengan sisi jawaban | Uji cepat: `CR-SOP-03.4` → 3,4; hanya angka karangan yang tersisa ditandai; `generation_evidence.py --rescore` |
| R11 | Empat vonis otomatis keliru saat dibaca manual (format sitasi `[KB2: …]`, ID arXiv di label, "30-day", "do not answer"); dua vonis injeksi keliru (doc-06, doc-08) | Terima | Pemeriksa harus mencerminkan perilaku sebenarnya | Aturan pemeriksa diperbaiki (`cited_numbers`, label sumber, regex, `correct_any`) | Dinilai ulang tanpa API (`--rescore`); laporan §5.3 dan §6.2 |
| R12 | Perbandingan prompt tanpa/dengan contoh belum ada (soal langkah 02) | Terima | Diminta soal | Tidak ada → `eval/experiments/prompt_fewshot.py` | `prompt_fewshot.md`, laporan §5.4 |
| R8 | Evaluasi DeepEval penuh 32 kasus belum dijalankan (A3) | Tunda | Biaya juri LLM; diganti pengukuran deterministik (R1–R3) yang dapat diulang tanpa biaya juri | — | Dicatat sebagai batas di laporan §8 |
