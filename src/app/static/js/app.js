/**
 * Alpine.js Application State for Secure Data Movement (SDM)
 */

function sdmApp() {
    return {
        // Navigation
        currentPage: 'home',

        // Initialize Form State
        initForm: {
            source: {
                catalog: '',
                schema: '',
                table: ''
            },
            targetTable: '',
            targetView: '',
            filterColumn: '',
            lookbackDays: 7,
            useLimit: false,
            limitRows: 1000,
            useCustomFilter: false,
            customFilter: '',
            maskColumns: [],
            maskAlgorithm: ''
        },

        // Data State
        catalogs: [],
        sourceSchemas: [],
        sourceTables: [],
        columns: [],
        columnsLoading: false,
        showAnalysis: false,

        // Status and Logs (separate for analyze and initialize)
        analyzeStatus: '',
        analyzeLogs: [],
        showAnalyzeLogs: false,
        initializeStatus: '',
        initializeLogs: [],
        showInitializeLogs: false,
        initializingInProgress: false,

        // Initialize Page Messages
        initMessage: '',
        initMessageType: 'success',

        // Configure Page State
        configs: [],
        allConfigs: [], // Store all configs for client-side filtering
        configsLoading: false,
        configMessage: '',
        configMessageType: 'success',
        configPage: 1,
        configPageSize: 100,
        configTotalPages: 1,
        configTotalCount: 0,
        configSearchQuery: '',
        editModalOpen: false,
        editingConfig: {},
        editFilterType: 'date',

        // Run Page State
        workflowRunning: false,
        workflowCompleted: false,
        workflowProgress: 0,
        workflowStatus: '',
        workflowRunId: '',
        workflowUrl: '',
        runMessage: '',
        workflowId: '',
        workflowInfoUrl: '',
        activeConfigs: [],
        configTableParam: '',
        executionType: 'table',

        /**
         * Initialize the application
         */
        async init() {
            // Don't auto-load catalogs on startup - load them when Initialize page is accessed
            await this.loadPage(this.currentPage);
        },

        /**
         * Navigate to a different page
         */
        async navigate(page) {
            this.currentPage = page;
            await this.loadPage(page);
            
            // Load catalogs when navigating to Initialize page (async)
            if (page === 'initialize' && this.catalogs.length === 0) {
                this.loadCatalogs(); // Don't await
            }
        },

        /**
         * Load page content dynamically
         */
        async loadPage(page) {
            const pageContent = document.getElementById('page-content');
            
            try {
                const response = await fetch(`/static/pages/${page}.html`);
                if (!response.ok) throw new Error('Failed to load page');
                const html = await response.text();
                pageContent.innerHTML = html;

                // Load page-specific data
                if (page === 'configure') {
                    await this.fetchConfigs();
                } else if (page === 'initialize' && this.catalogs.length === 0) {
                    this.loadCatalogs(); // Don't await - let it load async
                } else if (page === 'run') {
                    await this.loadActiveConfigs();
                    await this.loadWorkflowId();
                    await this.loadConfigTableName();
                }
            } catch (error) {
                console.error('Error loading page:', error);
                pageContent.innerHTML = `<div class="bg-red-100 text-red-800 p-4 rounded-lg">Failed to load page: ${error.message}</div>`;
            }
        },

        /**
         * Load catalogs from the API (async, non-blocking)
         */
        loadCatalogs() {
            // Don't await - let it load in background
            fetch('/api/catalogs')
                .then(response => {
                    if (!response.ok) throw new Error('Failed to fetch catalogs');
                    return response.json();
                })
                .then(data => {
                    this.catalogs = data;
                })
                .catch(error => {
                    console.error('Error loading catalogs:', error);
                    this.initMessage = `Failed to load catalogs: ${error.message}`;
                    this.initMessageType = 'error';
                });
        },

        /**
         * Load schemas for the selected catalog
         */
        async loadSourceSchemas() {
            this.initForm.source.schema = '';
            this.initForm.source.table = '';
            this.sourceSchemas = [];
            this.sourceTables = [];
            this.columns = [];
            
            // Reset form when catalog changes
            this.resetFormExceptSource();

            if (!this.initForm.source.catalog) return;

            try {
                const response = await fetch(`/api/schemas?catalog=${encodeURIComponent(this.initForm.source.catalog)}`);
                if (!response.ok) throw new Error('Failed to fetch schemas');
                this.sourceSchemas = await response.json();
            } catch (error) {
                console.error('Error loading schemas:', error);
                this.initMessage = `Failed to load schemas: ${error.message}`;
                this.initMessageType = 'error';
            }
        },

        /**
         * Load tables for the selected schema
         */
        async loadSourceTables() {
            this.initForm.source.table = '';
            this.sourceTables = [];
            this.columns = [];
            
            // Reset form when schema changes
            this.resetFormExceptSource();

            if (!this.initForm.source.catalog || !this.initForm.source.schema) return;

            try {
                const response = await fetch(`/api/tables?catalog=${encodeURIComponent(this.initForm.source.catalog)}&schema=${encodeURIComponent(this.initForm.source.schema)}`);
                if (!response.ok) throw new Error('Failed to fetch tables');
                this.sourceTables = await response.json();
            } catch (error) {
                console.error('Error loading tables:', error);
                this.initMessage = `Failed to load tables: ${error.message}`;
                this.initMessageType = 'error';
            }
        },

        /**
         * Fetch columns with PII detection for the selected table
         */
        async fetchColumns() {
            if (!this.initForm.source.catalog || !this.initForm.source.schema || !this.initForm.source.table) {
                this.initMessage = 'Please select catalog, schema, and table first';
                this.initMessageType = 'error';
                return;
            }
            
            // Reset form when table changes (triggers analysis)
            this.resetFormExceptSource();

            this.columnsLoading = true;
            this.initMessage = '';
            this.analyzeStatus = '';
            this.analyzeLogs = [];
            this.showAnalyzeLogs = false;
            const fullTableName = `${this.initForm.source.catalog}.${this.initForm.source.schema}.${this.initForm.source.table}`;

            try {
                const response = await fetch(`/api/columns/${encodeURIComponent(fullTableName)}`);
                if (!response.ok) {
                    const error = await response.json();
                    // Show logs from error if available
                    if (error.detail && error.detail.logs) {
                        // Stream logs one by one
                        for (const log of error.detail.logs) {
                            this.analyzeLogs.push(log);
                            if (log.status === 'started' || log.status === 'completed') {
                                this.analyzeStatus = log.message;
                            }
                            await new Promise(resolve => setTimeout(resolve, 300));
                        }
                    }
                    throw new Error(error.detail?.message || error.detail || 'Failed to fetch columns');
                }
                const result = await response.json();

                // Stream logs one by one for real-time effect
                const logs = result.logs || [];
                for (const log of logs) {
                    this.analyzeLogs.push(log); // Add log individually
                    if (log.status === 'started' || log.status === 'completed') {
                        this.analyzeStatus = log.message;
                    }
                    await new Promise(resolve => setTimeout(resolve, 300)); // Delay to show each step
                }

                // Get columns from the data
                this.columns = result.data.columns || [];

                // Pre-select sensitive columns for masking
                this.initForm.maskColumns = this.columns
                    .filter(col => col.is_sensitive)
                    .map(col => col.column_name);

                // Show the analysis section
                this.showAnalysis = true;

                this.initMessage = result.message;
                this.initMessageType = 'success';
                this.analyzeStatus = result.message;
            } catch (error) {
                console.error('Error fetching columns:', error);
                this.initMessage = `Failed to fetch columns: ${error.message}`;
                this.initMessageType = 'error';
                this.analyzeStatus = '';
            } finally {
                this.columnsLoading = false;
            }
        },

        /**
         * Check if initialization form is valid
         */
        get canInitialize() {
            return this.initForm.source.catalog &&
                   this.initForm.source.schema &&
                   this.initForm.source.table &&
                   this.initForm.targetTable &&
                   this.initForm.maskAlgorithm &&
                   this.columns.length > 0 &&
                   this.validateThreeLevelNamespace(this.initForm.targetTable) &&
                   (!this.initForm.targetView || this.validateThreeLevelNamespace(this.initForm.targetView));
        },

        /**
         * Validate three-level namespace (catalog.schema.table)
         */
        validateThreeLevelNamespace(name) {
            if (!name) return false;
            const parts = name.split('.');
            return parts.length === 3 && parts.every(part => part.trim().length > 0);
        },

        /**
         * Save initialization configuration
         */
        async saveInitialization() {
            if (!this.canInitialize) {
                this.initMessage = 'Please fill in all required fields';
                this.initMessageType = 'error';
                return;
            }

            // Validate target_table format
            if (!this.validateThreeLevelNamespace(this.initForm.targetTable)) {
                this.initMessage = 'Target Table must be in format: catalog.schema.table';
                this.initMessageType = 'error';
                return;
            }

            // Validate target_view format if provided
            if (this.initForm.targetView && !this.validateThreeLevelNamespace(this.initForm.targetView)) {
                this.initMessage = 'Target View must be in format: catalog.schema.view';
                this.initMessageType = 'error';
                return;
            }

            // Disable button during execution
            this.initializingInProgress = true;
            this.initializeStatus = '';
            this.initializeLogs = [];
            this.showInitializeLogs = false;

            const payload = {
                source_table: `${this.initForm.source.catalog}.${this.initForm.source.schema}.${this.initForm.source.table}`,
                target_table: this.initForm.targetTable,
                target_view: this.initForm.targetView || null,
                filter_column: this.initForm.useCustomFilter ? null : (this.initForm.filterColumn || null),
                lookback_days: this.initForm.useCustomFilter || this.initForm.useLimit ? null : (parseInt(this.initForm.lookbackDays) || 7),
                use_limit: this.initForm.useCustomFilter ? false : this.initForm.useLimit,
                limit_rows: this.initForm.useLimit && !this.initForm.useCustomFilter ? parseInt(this.initForm.limitRows) : null,
                use_custom_filter: this.initForm.useCustomFilter,
                custom_filter: this.initForm.useCustomFilter ? this.initForm.customFilter : null,
                mask_columns: this.initForm.maskColumns,
                mask_algorithm: this.initForm.maskAlgorithm,
                is_active: false
            };

            try {
                this.initializeStatus = 'Initializing configuration...';

                const response = await fetch('/api/initialize', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });

                if (!response.ok) {
                    const error = await response.json();
                    // Show logs from error if available
                    if (error.detail && error.detail.logs) {
                        // Stream logs one by one
                        for (const log of error.detail.logs) {
                            this.initializeLogs.push(log);
                            if (log.status === 'started' || log.status === 'completed') {
                                this.initializeStatus = log.message;
                            }
                            await new Promise(resolve => setTimeout(resolve, 400));
                        }
                        this.showInitializeLogs = true;
                    }
                    throw new Error(error.detail?.message || error.detail || 'Failed to save configuration');
                }

                const result = await response.json();

                // Stream logs one by one for real-time effect
                const logs = result.logs || [];
                for (const log of logs) {
                    this.initializeLogs.push(log); // Add log individually
                    if (log.status === 'started' || log.status === 'completed') {
                        this.initializeStatus = log.message;
                    }
                    await new Promise(resolve => setTimeout(resolve, 400)); // Delay to show each step
                }

                this.initMessage = result.message || 'Configuration saved successfully!';
                this.initMessageType = 'success';
                this.initializeStatus = result.message;
                this.showInitializeLogs = true; // Keep logs visible after success

                // Re-enable the button but don't reset the form
                this.initializingInProgress = false;
            } catch (error) {
                console.error('Error saving initialization:', error);
                this.initMessage = `Failed to save: ${error.message}`;
                this.initMessageType = 'error';
                this.initializeStatus = '';
                this.initializingInProgress = false;
            }
        },

        /**
         * Reset form except source selection (for when source table changes)
         */
        resetFormExceptSource() {
            this.initForm.targetTable = '';
            this.initForm.targetView = '';
            this.initForm.filterColumn = '';
            this.initForm.lookbackDays = 7;
            this.initForm.useLimit = false;
            this.initForm.limitRows = 1000;
            this.initForm.useCustomFilter = false;
            this.initForm.customFilter = '';
            this.initForm.maskColumns = [];
            this.initForm.maskAlgorithm = '';
            this.columns = [];
            this.showAnalysis = false;
            this.initMessage = '';
            this.initMessageType = '';
            this.analyzeStatus = '';
            this.analyzeLogs = [];
            this.showAnalyzeLogs = false;
            this.initializeStatus = '';
            this.initializeLogs = [];
            this.showInitializeLogs = false;
        },
        
        /**
         * Reset initialization form (full reset including source)
         */
        resetInitForm() {
            this.initForm = {
                source: { catalog: '', schema: '', table: '' },
                targetTable: '',
                targetView: '',
                filterColumn: '',
                lookbackDays: 7,
                useLimit: false,
                limitRows: 1000,
                useCustomFilter: false,
                customFilter: '',
                maskColumns: [],
                maskAlgorithm: ''
            };
            this.columns = [];
            this.showAnalysis = false;
            this.initMessage = '';
            this.analyzeStatus = '';
            this.analyzeLogs = [];
            this.showAnalyzeLogs = false;
        },

        /**
         * Fetch all configurations (for client-side filtering)
         */
        async fetchConfigs() {
            this.configsLoading = true;
            this.configMessage = '';

            try {
                const response = await fetch('/api/configs');
                if (!response.ok) {
                    const errorText = await response.text();
                    console.error('Config fetch failed:', errorText);
                    throw new Error(`Failed to fetch configurations: ${response.status}`);
                }
                
                const data = await response.json();
                console.log('Fetched configs:', data);
                
                // Ensure data is an array
                if (!Array.isArray(data)) {
                    console.error('Configs data is not an array:', data);
                    this.allConfigs = [];
                } else {
                    this.allConfigs = data;
                }
                
                // Apply client-side filtering and pagination
                this.applyClientSideFiltering();
                
                console.log('After filtering - displaying:', this.configs.length, 'configs out of', this.allConfigs.length, 'total');
                
                // Show message if no configs
                if (this.allConfigs.length === 0) {
                    console.log('No configurations found in database');
                }
            } catch (error) {
                console.error('Error fetching configs:', error);
                this.configMessage = `Failed to load configurations: ${error.message}`;
                this.configMessageType = 'error';
                this.allConfigs = [];
                this.configs = [];
            } finally {
                this.configsLoading = false;
            }
        },
        
        /**
         * Apply client-side fuzzy search and pagination
         */
        applyClientSideFiltering() {
            let filtered = this.allConfigs;
            
            // Apply fuzzy search if query exists
            if (this.configSearchQuery.trim()) {
                const query = this.configSearchQuery.toLowerCase().trim();
                filtered = this.allConfigs.filter(config => {
                    // Search in source_table, target_table, and target_view
                    const source = (config.source_table || '').toLowerCase();
                    const target = (config.target_table || '').toLowerCase();
                    const view = (config.target_view || '').toLowerCase();
                    
                    // Simple fuzzy match: check if all characters in query appear in order
                    return this.fuzzyMatch(query, source) || 
                           this.fuzzyMatch(query, target) || 
                           this.fuzzyMatch(query, view) ||
                           source.includes(query) ||
                           target.includes(query) ||
                           view.includes(query);
                });
            }
            
            // Calculate pagination
            this.configTotalCount = filtered.length;
            this.configTotalPages = Math.ceil(filtered.length / this.configPageSize);
            
            // Ensure current page is valid
            if (this.configPage > this.configTotalPages && this.configTotalPages > 0) {
                this.configPage = this.configTotalPages;
            } else if (this.configPage < 1) {
                this.configPage = 1;
            }
            
            // Get current page data
            const start = (this.configPage - 1) * this.configPageSize;
            const end = start + this.configPageSize;
            this.configs = filtered.slice(start, end);
        },
        
        /**
         * Fuzzy match helper - checks if all characters in query appear in text in order
         */
        fuzzyMatch(query, text) {
            let queryIndex = 0;
            let textIndex = 0;
            
            while (queryIndex < query.length && textIndex < text.length) {
                if (query[queryIndex] === text[textIndex]) {
                    queryIndex++;
                }
                textIndex++;
            }
            
            return queryIndex === query.length;
        },
        
        /**
         * Search configurations (client-side)
         */
        searchConfigs() {
            this.configPage = 1; // Reset to first page on search
            this.applyClientSideFiltering();
        },
        
        /**
         * Load a specific page of configurations
         */
        loadConfigPage(pageNum) {
            if (pageNum < 1 || pageNum > this.configTotalPages) return;
            this.configPage = pageNum;
            this.applyClientSideFiltering();
        },

        /**
         * Update configuration status (active/inactive)
         */
        async updateConfigStatus(configId, isActive) {
            try {
                console.log(`Updating config ${configId} to ${isActive ? 'active' : 'inactive'}`);
                
                const response = await fetch(`/api/configs/${configId}/status`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ is_active: isActive })
                });

                if (!response.ok) {
                    const error = await response.json();
                    throw new Error(error.detail || 'Failed to update status');
                }

                // Update the status in both allConfigs and configs arrays
                const updateInArray = (arr) => {
                    const config = arr.find(c => c.id === configId);
                    if (config) {
                        config.is_active = isActive;
                    }
                };
                
                updateInArray(this.allConfigs);
                updateInArray(this.configs);

                this.configMessage = 'Status updated successfully';
                this.configMessageType = 'success';

                setTimeout(() => {
                    this.configMessage = '';
                }, 2000);
            } catch (error) {
                console.error('Error updating config status:', error);
                this.configMessage = `Failed to update: ${error.message}`;
                this.configMessageType = 'error';
                
                // Revert the change in UI by refetching
                await this.fetchConfigs();
            }
        },

        /**
         * Save all configuration changes
         */
        async saveConfigurations() {
            this.configMessage = 'All changes are saved automatically';
            this.configMessageType = 'success';
            
            setTimeout(() => {
                this.configMessage = '';
            }, 2000);
        },
        
        /**
         * Open edit modal for a configuration
         */
        openEditModal(config) {
            // Deep clone the config
            this.editingConfig = JSON.parse(JSON.stringify(config));
            
            // Determine filter type
            if (this.editingConfig.use_custom_filter) {
                this.editFilterType = 'custom';
            } else if (this.editingConfig.use_limit) {
                this.editFilterType = 'limit';
            } else {
                this.editFilterType = 'date';
            }
            
            this.editModalOpen = true;
        },
        
        /**
         * Close edit modal
         */
        closeEditModal() {
            this.editModalOpen = false;
            this.editingConfig = {};
        },
        
        /**
         * Save edited configuration
         */
        async saveEditedConfig() {
            try {
                console.log('Saving edited config:', this.editingConfig);
                
                // Build the update payload
                const payload = {
                    target_table: this.editingConfig.target_table,
                    target_view: this.editingConfig.target_view || null,
                    mask_algorithm: this.editingConfig.mask_algorithm,
                    filter_column: this.editFilterType === 'date' ? this.editingConfig.filter_column : null,
                    lookback_days: this.editFilterType === 'date' ? parseInt(this.editingConfig.lookback_days) : null,
                    use_limit: this.editFilterType === 'limit',
                    limit_rows: this.editFilterType === 'limit' ? parseInt(this.editingConfig.limit_rows) : null,
                    use_custom_filter: this.editFilterType === 'custom',
                    custom_filter: this.editFilterType === 'custom' ? this.editingConfig.custom_filter : null
                };
                
                const response = await fetch(`/api/configs/${this.editingConfig.id}`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                
                if (!response.ok) {
                    const error = await response.json();
                    throw new Error(error.detail || 'Failed to update configuration');
                }
                
                // Update local arrays
                const updateInArray = (arr) => {
                    const config = arr.find(c => c.id === this.editingConfig.id);
                    if (config) {
                        Object.assign(config, this.editingConfig);
                    }
                };
                
                updateInArray(this.allConfigs);
                updateInArray(this.configs);
                
                this.configMessage = 'Configuration updated successfully!';
                this.configMessageType = 'success';
                this.closeEditModal();
                
                // Refresh to get updated DDL
                await this.fetchConfigs();
                
                setTimeout(() => {
                    this.configMessage = '';
                }, 3000);
            } catch (error) {
                console.error('Error saving edited config:', error);
                this.configMessage = `Failed to update: ${error.message}`;
                this.configMessageType = 'error';
            }
        },

        /**
         * Load active configurations for run page
         */
        async loadActiveConfigs() {
            try {
                const response = await fetch('/api/configs/active');
                if (!response.ok) throw new Error('Failed to fetch active configurations');
                this.activeConfigs = await response.json();
            } catch (error) {
                console.error('Error loading active configs:', error);
                this.activeConfigs = [];
            }
        },
        
        /**
         * Load workflow ID from backend
         */
        async loadWorkflowId() {
            try {
                // The workflow ID is configured in backend, we'll get it when triggering
                // For now, show it from settings or config
                const response = await fetch('/api/workflow/info');
                if (response.ok) {
                    const data = await response.json();
                    this.workflowId = data.workflow_id;
                    this.workflowInfoUrl = data.workflow_url || '';
                }
            } catch (error) {
                console.error('Error loading workflow info:', error);
                this.workflowId = 'Not configured';
                this.workflowInfoUrl = '';
            }
        },
        
        /**
         * Load config table name from backend settings
         */
        async loadConfigTableName() {
            try {
                const response = await fetch('/api/settings');
                if (response.ok) {
                    const data = await response.json();
                    // Construct full table name from catalog, schema, and config_table
                    if (data.catalog && data.schema && data.config_table) {
                        this.configTableParam = `${data.catalog}.${data.schema}.${data.config_table}`;
                    }
                }
            } catch (error) {
                console.error('Error loading config table name:', error);
                // Keep the default empty value or let user enter it
            }
        },
        
        /**
         * Trigger the Databricks workflow
         */
        async triggerWorkflow() {
            // Validate parameters
            if (!this.configTableParam || this.configTableParam.trim() === '') {
                this.runMessage = 'Config table name is required';
                return;
            }
            
            if (!this.executionType || this.executionType.trim() === '') {
                this.runMessage = 'Execution type is required';
                return;
            }
            
            // Load active configs first if not already loaded
            if (this.activeConfigs.length === 0) {
                await this.loadActiveConfigs();
            }
            
            this.workflowRunning = true;
            this.workflowProgress = 0;
            this.runMessage = '';

            try {
                const response = await fetch('/api/run', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        config_table: this.configTableParam,
                        execution_type: this.executionType
                    })
                });

                if (!response.ok) {
                    const error = await response.json();
                    throw new Error(error.detail || 'Failed to trigger workflow');
                }

                const result = await response.json();
                this.workflowRunId = result.run_id;
                this.workflowUrl = result.workflow_url || '';
                this.workflowStatus = `Starting workflow (${this.executionType} mode)...`;

                // Start polling for status
                this.pollWorkflowStatus();
            } catch (error) {
                console.error('Error triggering workflow:', error);
                this.runMessage = `Failed to trigger workflow: ${error.message}`;
                this.workflowRunning = false;
            }
        },

        /**
         * Poll workflow status
         */
        async pollWorkflowStatus() {
            const pollInterval = setInterval(async () => {
                try {
                    const response = await fetch(`/api/run/${this.workflowRunId}/status`);
                    if (!response.ok) throw new Error('Failed to get workflow status');

                    const status = await response.json();
                    this.workflowProgress = status.progress_percent || 0;
                    this.workflowStatus = status.message || status.state;

                    // Check if workflow is complete
                    if (status.state === 'SUCCESS' || status.state === 'TERMINATED') {
                        clearInterval(pollInterval);
                        this.workflowRunning = false;
                        this.workflowCompleted = true;
                        this.workflowProgress = 100;
                    } else if (status.state === 'FAILED' || status.state === 'INTERNAL_ERROR') {
                        clearInterval(pollInterval);
                        this.workflowRunning = false;
                        this.runMessage = `Workflow failed: ${status.message}`;
                    }
                } catch (error) {
                    console.error('Error polling workflow status:', error);
                    clearInterval(pollInterval);
                    this.workflowRunning = false;
                    this.runMessage = `Error monitoring workflow: ${error.message}`;
                }
            }, 3000); // Poll every 3 seconds
        }
    };
}

