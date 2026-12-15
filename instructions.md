# Project 1 master guide: system contracts and AI integration

## Start here

Build a small AI integration between two systems.

Your project must receive structured or unstructured input. It must use an LLM for one defined transformation and send a validated result to another system through an API.

The main goal is to design the contracts between systems. The LLM is one component inside the integration. It does not control the whole workflow.

This project does not require agents, MCP, or RAG.

## Why this project matters

Real AI work often fails at the boundaries between systems. One system sends data in one shape. Another system expects a different shape. The integration must handle missing fields, invalid values, failed requests, and repeated requests.

You will practice the skills from Weeks 1 and 2:

1. Python data structures and JSON.
2. LLM API calls and prompt design.
3. Input and output validation.
4. API integration patterns.
5. Clear instructions for coding agents in `agents.md`.

## Project at a glance

| Item | Requirement |
| --- | --- |
| Project | System Contracts and AI Integration |
| Project number | Project 1 |
| Duration | 5 days |
| Format | Individual or pair, as assigned by the instructor |
| AI architecture | One direct LLM integration |
| Required systems | One input system and one output system |
| Required documentation | `README.md` and `agents.md` |
| Required delivery | Working repository and submitted link |

## Learning objectives

By the end of this project, you can:

- Define the contract between two systems.
- Transform data with an LLM without losing required facts.
- Validate input and output JSON.
- Call an external API and handle its response.
- Handle missing data, invalid data, API failure, and duplicate requests.
- Use `agents.md` to guide a coding agent during implementation.
- Explain which work belongs to deterministic code and which work belongs to the LLM.

## The product you will build

Create one integration with this flow:

1. Receive data from a source system.
2. Validate the input.
3. Select the fields that the LLM needs.
4. Ask the LLM to perform one defined transformation.
5. Validate the LLM result.
6. Send the result to a destination system.
7. Save evidence of the request, response, and final destination record.

Use deterministic code for identifiers, permissions, numeric values, dates, and routing rules. Use the LLM for language transformation, classification, extraction, or summarization.

## Use case choices

You may propose another real use case. Your use case must include two systems, one LLM transformation, and a clear output contract.

### Suggestion 1: meeting notes to a work system

- **Input system:** Transcript, notes file, or meeting API.
- **LLM task:** Extract decisions, tasks, owners, and due dates.
- **Output system:** Slack, Notion, Linear, Trello, or another work API.
- **Output:** A channel update, page, or task record.
- **Main contract question:** What happens when the owner or due date is missing?

### Suggestion 2: customer feedback to a reporting system

- **Input system:** Survey API, CSV export, or form submission.
- **LLM task:** Assign a topic and sentiment and write a short summary.
- **Output system:** Google Sheets, Airtable, a database, or a dashboard data file.
- **Output:** A row with fixed category values and a traceable source ID.
- **Main contract question:** How do you keep category values consistent across records?

## Required system contract

Document the contract in `README.md` or `contracts.md`.

### Input contract

Define:

- Source system.
- Request method or file format.
- Required fields.
- Optional fields.
- Field types.
- Example valid input.
- Example invalid input.

### LLM contract

Define:

- The task that the LLM performs.
- The context that the LLM receives.
- The required output format.
- Allowed category values.
- Fields that the LLM must not invent.
- The response used when the source lacks information.

### Output contract

Define:

- Destination system.
- Request method.
- Required output fields.
- Field types and allowed values.
- Example valid output.
- Example rejected output.
- Evidence that links the output to the source record.

## Required failure handling

Handle at least these cases:

- Missing required input field.
- Invalid input type.
- LLM response that is not valid JSON.
- LLM response with a missing required field.
- Destination API failure.
- Duplicate source record.

Return a clear error message. Do not send an invalid result to the destination system.

## Required use of `agents.md`

Create `agents.md` before you ask a coding agent to implement the project.

The file must include:

- Project purpose.
- Active scope.
- System contracts.
- Repository map.
- Commands to run and test.
- Definition of done.
- Rules for handling secrets.
- Rules for changing files.
- A list of work that is out of scope.

Your coding agent must use `agents.md` as project instructions. The agent must not design an agent-based product for this project.

## Scope limits

- Solve one real business problem.
- Integrate at least two systems, including one API destination.
- Use one or two LLM transformations that serve the defined workflow.
- Build a complete happy path and test important failure paths.
- Use public, synthetic, or course-provided data.
- Keep API credentials in environment variables.
- Do not build agents.
- Do not use MCP.
- Do not use RAG.
- Do not build a multi-tenant product.
- Do not add extra systems before the required path works.

## Five-day work plan

### Day 1: choose the problem and define contracts

- Choose a use case.
- Name the source and destination systems.
- Write the input, LLM, and output contracts.
- Create `agents.md`.
- Define measurable success criteria and scope limits.
- Draw the system flow and identify trust boundaries.

### Day 2: design the integration

- Create the repository and environment setup.
- Implement source loading and input validation.
- Implement the destination API client or a safe mock.
- Test both system connections without the LLM.

### Day 3: add the AI transformation

- Write and test the prompt.
- Call the LLM with only the required fields.
- Validate the LLM output against the output contract.
- Complete one end-to-end run.

### Day 4: test and improve reliability

- Test missing fields, invalid types, malformed LLM output, API failure, and duplicate input.
- Add clear logs and user-facing errors.
- Record evidence for successful and failed runs.
- Update `agents.md` if implementation work exposed unclear instructions.

### Day 5: present and submit

- Run the application from a clean environment.
- Prepare and deliver a 5 to 7 minute presentation.
- Demonstrate the end-to-end workflow and one failure case.
- Explain the contracts, system boundaries, and role of the LLM.
- Submit the repository link and all required evidence.

## Suggested repository structure

```text
project-1/
├── README.md
├── agents.md
├── contracts.md
├── src/
│   ├── input_validation.py
│   ├── llm_transform.py
│   ├── output_validation.py
│   └── integration.py
├── examples/
│   ├── input_valid.json
│   ├── input_invalid.json
│   ├── llm_response.json
│   └── output_record.json
├── tests/
├── requirements.txt
└── .env.example
```

## Mandatory deliverables

Submit one repository link that contains:

- A working integration.
- `README.md` with purpose, setup, run instructions, and file map.
- `agents.md` used during implementation.
- Input, LLM, and output contracts.
- At least one valid input example.
- At least one invalid input example.
- One generated LLM result.
- One destination-system result or a safe mock response.
- Error evidence for at least two failure cases.
- Dependency information.
- Environment variable names without secrets.

The Project 1 delivery is mandatory.

## Demonstration

Use 5 to 7 minutes on Day 5:

1. State the real-life problem.
2. Show the source and destination systems.
3. Show the input contract.
4. Run the happy path.
5. Show the validated LLM result in the destination system.
6. Trigger one failure case.
7. Explain one decision from `agents.md`.

## Evaluation rubric

Score each outcome from 0 to 2. The total score is 10.

| Outcome | 0: does not meet | 1: meets | 2: exceeds |
| --- | --- | --- | --- |
| System contracts | Contracts are missing or unclear | You document the input, LLM, and output contracts | The contracts include types, examples, rejection rules, and traceability |
| AI integration | No working LLM transformation | The LLM transforms input and produces a useful result | The prompt is precise and the code limits the LLM to its assigned role |
| API integration | Destination integration is missing or broken | The system sends a valid result to the destination | The integration handles authentication, retries, duplicates, and clear responses |
| Reliability | Invalid data reaches the destination | You handle at least two failure cases | Validation covers all required failure cases with useful evidence |
| `agents.md` and documentation | Missing or not used | You provide `agents.md`, README, setup, and demo | The instructions are precise, they control the scope, and another student can reproduce the project |

## Definition of done

- [ ] You define one real-life use case.
- [ ] You name one input system and one output system.
- [ ] You write the input, LLM, and output contracts.
- [ ] The happy path runs.
- [ ] The LLM performs one defined transformation.
- [ ] The output passes validation before delivery.
- [ ] You handle at least four failure cases.
- [ ] `agents.md` guides the implementation.
- [ ] README and setup instructions are complete.
- [ ] You include examples and evidence.
- [ ] You deliver the Day 5 presentation.
- [ ] You submit the mandatory Project 1 link.

## Source files

This project applies API, JSON, LLM, prompt, and integration skills. Students use `agents.md` to guide coding agents. The application itself does not require autonomous agents, MCP, or RAG.

1. 1\. Python data structures and JSON.
2. 2\. LLM API calls and prompt design.
3. 3\. Input and output validation.
4. 4\. API integration patterns.
5. 5\. Clear instructions for coding agents in `agents.md`.

- • Define the contract between two systems.
- • Transform data with an LLM without losing required facts.
- • Validate input and output JSON.
- • Call an external API and handle its response.
- • Handle missing data, invalid data, API failure, and duplicate requests.
- • Use `agents.md` to guide a coding agent during implementation.
- • Explain which work belongs to deterministic code and which work belongs to the LLM.

1. 1\. Receive data from a source system.
2. 2\. Validate the input.
3. 3\. Select the fields that the LLM needs.
4. 4\. Ask the LLM to perform one defined transformation.
5. 5\. Validate the LLM result.
6. 6\. Send the result to a destination system.
7. 7\. Save evidence of the request, response, and final destination record.

- • **Input system:** Transcript, notes file, or meeting API.
- • **LLM task:** Extract decisions, tasks, owners, and due dates.
- • **Output system:** Slack, Notion, Linear, Trello, or another work API.
- • **Output:** A channel update, page, or task record.
- • **Main contract question:** What happens when the owner or due date is missing?
- • **Input system:** Survey API, CSV export, or form submission.
- • **LLM task:** Assign a topic and sentiment and write a short summary.
- • **Output system:** Google Sheets, Airtable, a database, or a dashboard data file.
- • **Output:** A row with fixed category values and a traceable source ID.
- • **Main contract question:** How do you keep category values consistent across records?
- • Source system.
- • Request method or file format.
- • Required fields.
- • Optional fields.
- • Field types.
- • Example valid input.
- • Example invalid input.
- • The task that the LLM performs.
- • The context that the LLM receives.
- • The required output format.
- • Allowed category values.
- • Fields that the LLM must not invent.
- • The response used when the source lacks information.
- • Destination system.
- • Request method.
- • Required output fields.
- • Field types and allowed values.
- • Example valid output.
- • Example rejected output.
- • Evidence that links the output to the source record.
- • Missing required input field.
- • Invalid input type.
- • LLM response that is not valid JSON.
- • LLM response with a missing required field.
- • Destination API failure.
- • Duplicate source record.
- • Project purpose.
- • Active scope.
- • System contracts.
- • Repository map.
- • Commands to run and test.
- • Definition of done.
- • Rules for handling secrets.
- • Rules for changing files.
- • A list of work that is out of scope.
- • Solve one real business problem.
- • Integrate at least two systems, including one API destination.
- • Use one or two LLM transformations that serve the defined workflow.
- • Build a complete happy path and test important failure paths.
- • Use public, synthetic, or course-provided data.
- • Keep API credentials in environment variables.
- • Do not build agents.
- • Do not use MCP.
- • Do not use RAG.
- • Do not build a multi-tenant product.
- • Do not add extra systems before the required path works.
- • Choose a use case.
- • Name the source and destination systems.
- • Write the input, LLM, and output contracts.
- • Create `agents.md`.
- • Define measurable success criteria and scope limits.
- • Draw the system flow and identify trust boundaries.
- • Create the repository and environment setup.
- • Implement source loading and input validation.
- • Implement the destination API client or a safe mock.
- • Test both system connections without the LLM.
- • Write and test the prompt.
- • Call the LLM with only the required fields.
- • Validate the LLM output against the output contract.
- • Complete one end-to-end run.
- • Test missing fields, invalid types, malformed LLM output, API failure, and duplicate input.
- • Add clear logs and user-facing errors.
- • Record evidence for successful and failed runs.
- • Update `agents.md` if implementation work exposed unclear instructions.
- • Run the application from a clean environment.
- • Prepare and deliver a 5 to 7 minute presentation.
- • Demonstrate the end-to-end workflow and one failure case.
- • Explain the contracts, system boundaries, and role of the LLM.
- • Submit the repository link and all required evidence.
- • A working integration.
- • `README.md` with purpose, setup, run instructions, and file map.
- • `agents.md` used during implementation.
- • Input, LLM, and output contracts.
- • At least one valid input example.
- • At least one invalid input example.
- • One generated LLM result.
- • One destination-system result or a safe mock response.
- • Error evidence for at least two failure cases.
- • Dependency information.
- • Environment variable names without secrets.

1. 1\. State the real-life problem.
2. 2\. Show the source and destination systems.
3. 3\. Show the input contract.
4. 4\. Run the happy path.
5. 5\. Show the validated LLM result in the destination system.
6. 6\. Trigger one failure case.
7. 7\. Explain one decision from `agents.md`.

- •  You define one real-life use case.
- •  You name one input system and one output system.
- •  You write the input, LLM, and output contracts.
- •  The happy path runs.
- •  The LLM performs one defined transformation.
- •  The output passes validation before delivery.
- •  You handle at least four failure cases.
- •  `agents.md` guides the implementation.
- •  README and setup instructions are complete.
- •  You include examples and evidence.
- •  You deliver the Day 5 presentation.
- •  You submit the mandatory Project 1 link.
