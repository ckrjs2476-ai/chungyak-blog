---
title: "공모주 청약 증거금 계산기"
slug: "calculator"
publish: true
---
기업과 청약할 주식 수를 고르면 넣어야 할 청약 증거금을 계산하고, 그 기업의 공모 규모가 최근 공모 기업 가운데 몇 위인지 함께 보여 줘요. 공모가는 DART 증권신고서 기준이고 2026-12-28에 집계했어요.

<div id="calc" style="border:1px solid #d0d7de;border-radius:8px;padding:16px;margin:1em 0;"><p><label>공모 기업<br><select id="co" style="width:100%;padding:6px;box-sizing:border-box;"><option value="01182790">범한메카텍 (2027년 01월 25일 ~ 2027년 01월 26일)</option><option value="01076240">비앤비코리아 (2027년 01월 21일 ~ 2027년 01월 22일)</option><option value="01403198">제이앤티지 (2027년 01월 13일 ~ 2027년 01월 14일)</option><option value="01044092">이나인페이 (2027년 01월 19일 ~ 2027년 01월 20일)</option><option value="01912128">태석광학 (2027년 01월 18일 ~ 2027년 01월 19일)</option><option value="01136597">마더스제약 (2026년 12월 08일 ~ 2026년 12월 09일)</option><option value="01013612">피지티 (2027년 01월 26일 ~ 2027년 01월 27일)</option><option value="01077540">씨아이에스케미칼 (2027년 01월 21일 ~ 2027년 01월 22일)</option><option value="01625480">바이다 (2027년 02월 02일 ~ 2027년 02월 03일)</option><option value="02057525">비엔케이제4호기업인수목적 (2027년 01월 11일 ~ 2027년 01월 12일)</option></select></label></p><p><label>청약할 주식 수(주)<br><input id="qty" type="number" inputmode="numeric" min="0" value="10" style="width:100%;padding:6px;box-sizing:border-box;"></label></p><p><label>증거금률(%, 증권사 공고 확인)<br><input id="rate" type="number" inputmode="numeric" min="0" max="100" value="50" style="width:100%;padding:6px;box-sizing:border-box;"></label></p><p id="out" style="font-size:18px;font-weight:bold;margin:.6em 0;"></p><p id="cmp" style="margin:0;line-height:1.7;"></p></div>

<script>(function(){var D={"n":8,"med":348.8,"r":[["01182790","범한메카텍",22800,"2027년 01월 25일 ~ 2027년 01월 26일",1,1983.6],["01076240","비앤비코리아",60000,"2027년 01월 21일 ~ 2027년 01월 22일",2,1231.8],["01403198","제이앤티지",21000,"2027년 01월 13일 ~ 2027년 01월 14일",3,810.6],["01044092","이나인페이",7500,"2027년 01월 19일 ~ 2027년 01월 20일",null,480.0],["01912128","태석광학",17500,"2027년 01월 18일 ~ 2027년 01월 19일",4,433.6],["01136597","마더스제약",11000,"2026년 12월 08일 ~ 2026년 12월 09일",5,264.0],["01013612","피지티",15000,"2027년 01월 26일 ~ 2027년 01월 27일",6,210.0],["01077540","씨아이에스케미칼",5000,"2027년 01월 21일 ~ 2027년 01월 22일",7,200.0],["01625480","바이다",7000,"2027년 02월 02일 ~ 2027년 02월 03일",8,154.0],["02057525","비엔케이제4호기업인수목적",2000,"2027년 01월 11일 ~ 2027년 01월 12일",null,150.0]]};function v(i){return parseFloat(document.getElementById(i).value)||0}function f(){var g=document.getElementById("co").value,x=D.r.filter(function(z){return z[0]==g})[0];if(!x)return;var q=v("qty"),r=v("rate"),w=Math.round(x[2]*q*r/100);document.getElementById("out").textContent="필요한 증거금: "+w.toLocaleString()+"원";document.getElementById("cmp").textContent=x[1]+" 공모가 "+x[2].toLocaleString()+"원 × "+q+"주 × 증거금률 "+r+"%로 계산했어요. 청약 금액 전체는 "+(x[2]*q).toLocaleString()+"원이에요. "+(x[4]?"공모 규모는 "+x[5].toLocaleString()+"억 원으로 최근 스팩을 뺀 "+D.n+"곳 가운데 큰 순서로 "+x[4]+"위(중앙값 "+D.med+"억 원)예요.":"기업인수목적회사(스팩)라 공모 규모 순위에서는 뺐어요.")}["co","qty","rate"].forEach(function(i){var e=document.getElementById(i);e.addEventListener("input",f);e.addEventListener("change",f)});f()})();</script>

## 증거금은 이렇게 계산해요

청약 증거금은 공모가에 청약 주식 수를 곱한 금액에 증거금률을 곱한 돈이에요. 증거금률과 최소 청약 주식 수는 주관 증권사 공고에서 정하니, 청약 전에 꼭 확인해 주세요.

공모가가 아직 희망 범위로만 나와 있는 기업은 확정 공모가가 나오면 다시 계산해서 갱신해요. 배정 주식 수는 경쟁률에 따라 정해져서 이 계산기로는 알 수 없어요.

기업마다 자금 사용 계획과 구조는 개별 글에, 공모 규모 전체 순위는 순위표 페이지에 정리했어요.
