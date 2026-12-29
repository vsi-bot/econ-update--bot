"""Cek sementara: sumber gratis mana yang bisa diakses dari runner GitHub."""
import requests, time
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
Y = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range=10y&interval=1d"
F = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
URL = {
 # harga harian
 "yahoo Brent BZ=F": Y.format("BZ=F"), "yahoo Newcastle MTF=F": Y.format("MTF=F"),
 "yahoo emas GC=F": Y.format("GC=F"), "yahoo tembaga HG=F": Y.format("HG=F"),
 "yahoo gandum ZW=F": Y.format("ZW=F"), "yahoo bungkil ZM=F": Y.format("ZM=F"),
 "yahoo kakao CC=F": Y.format("CC=F"), "yahoo kopi KC=F": Y.format("KC=F"),
 "yahoo aluminium ALI=F": Y.format("ALI=F"), "yahoo HRC HRC=F": Y.format("HRC=F"),
 "yahoo etanol": Y.format("CU=F"), "yahoo IDR=X": Y.format("IDR=X"),
 "LBMA emas json": "https://prices.lbma.org.uk/json/gold_pm.json",
 "westmetall LME nikel": "https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Ni_cash",
 "westmetall LME timah": "https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Sn_cash",
 # bulanan IMF lewat FRED
 "FRED Newcastle bln": F.format("PCOALAUUSDM"), "FRED CPO bln": F.format("PPOILUSDM"),
 "FRED nikel bln": F.format("PNICKUSDM"), "FRED timah bln": F.format("PTINUSDM"),
 "FRED Brent harian": F.format("DCOILBRENTEU"), "FRED yield ID 10y": F.format("IRLTLT01IDM156N"),
 "FRED susu": F.format("PDAIRYUSDM"),
 # Indonesia
 "KPBN CPO": "https://www.kpbn.co.id/market.php", "ESDM HBA": "https://www.minerba.esdm.go.id/harga_acuan",
 "ESDM MODI": "https://modi.esdm.go.id/", "BI IKK": "https://www.bi.go.id/id/publikasi/laporan/Default.aspx",
 "BI JISDOR": "https://www.bi.go.id/id/statistik/informasi-kurs/jisdor/default.aspx",
 "BPS webapi": "https://webapi.bps.go.id/v1/api/list/model/subject/domain/0000/key/x",
 "OJK SPI": "https://ojk.go.id/id/kanal/perbankan/data-dan-statistik/statistik-perbankan-indonesia/default.aspx",
 "Gaikindo": "https://www.gaikindo.or.id/indonesian-automobile-industry-data/",
 "AISI": "https://www.aisi.or.id/statistic/", "GDT": "https://www.globaldairytrade.info/en/product-results/",
 "SKK Migas": "https://www.skkmigas.go.id/", "DJPPR": "https://www.djppr.kemenkeu.go.id/",
 "PHBI pangan": "https://www.bi.go.id/hargapangan", "Bapanas panel": "https://panelharga.badanpangan.go.id/",
 "TV scanner": "https://scanner.tradingview.com/futures/scan",
}
for k, u in URL.items():
    try:
        if k == "TV scanner":
            r = requests.post(u, json={"symbols": {"tickers": ["MYX:FCPO1!", "ICEEUR:NCF1!", "COMEX:HRC1!"]}, "columns": ["close"]}, headers=UA, timeout=25)
        else:
            r = requests.get(u, headers=UA, timeout=25)
        print(f"PROBE|{k}|{r.status_code}|{len(r.content)}|{r.text[:160].replace(chr(10),' ')!r}")
    except Exception as e:
        print(f"PROBE|{k}|ERR|{type(e).__name__}: {str(e)[:120]}")
    time.sleep(0.5)
