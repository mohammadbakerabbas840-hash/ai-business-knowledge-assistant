# Portfolio demo

**Scenario.** You are the operations lead at Example Company, a fictional organization. An employee needs to verify the leave policy and a manager wants a revenue breakdown. Run the application in local mode in a disposable workspace.

| Step | Show | Expected result |
| --- | --- | --- |
| 1 | Sign in with a synthetic account. Create an Example Company demo workspace. Upload [the fictional handbook](samples/company-policy.txt) and wait for **Ready**. | The document appears in the private workspace library. |
| 2 | Select the handbook and ask “How many days of annual leave do employees receive?” | The answer cites the handbook’s 20 paid days. Open the citation to show its supporting text. |
| 3 | Ask “Who invented the telescope?” | The supplied handbook contains no answer. The assistant reports insufficient evidence. |
| 4 | Switch the interface to Arabic and ask “كم عدد أيام الإجازة السنوية للموظفين؟” | The workspace reads right to left, and the cited Arabic passage reports 20 days. |
| 5 | Upload [the synthetic revenue CSV](samples/portfolio-revenue.csv). Open Spreadsheet analytics and run `Total Revenue by Department`. | Sales totals 23.00 USD and Ops totals 4.00 USD. Show the chart and source rows, then download a report. |

Use the readiness endpoint before presenting. Keep the demonstration on a loopback or otherwise authorized private stage. Show the locally verified runtime and explain that workspace permissions and source citations apply to each request.
